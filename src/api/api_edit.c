/* Changing the song. Every request is checked completely before anything is touched. */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "api_internal.h"
#include "../pt2_audio.h"
#include "../pt2_edit.h"
#include "../pt2_helpers.h"
#include "../pt2_mouse.h"
#include "../pt2_paula.h"
#include "../pt2_replayer.h"
#include "../pt2_sampler.h"
#include "../pt2_tables.h"
#include "../pt2_textout.h"
#include "../pt2_visuals.h"
#include "../pt2_visuals_sync.h"

#define MAX_OPS 256

void apiRefreshGui(void)
{
	// keep the display pointers inside the order list
	const int32_t last = song->header.songLength-1;
	editor.currPatternDisp = &song->header.patternTable[song->currPos];
	editor.currPosEdPattDisp = &song->header.patternTable[(song->currPos > last) ? last : song->currPos];

	ui.updateSongName = true;
	ui.updateSongPos = true;
	ui.updateSongPattern = true;
	ui.updateSongLength = true;
	ui.updatePatternData = true;
	if (ui.posEdScreenShown)
		ui.updatePosEd = true;

	updateCurrSample(); // also the song size
}

void apiMarkModified(void)
{
	updateWindowTitle(MOD_IS_MODIFIED);
}

/* Notes that are sounding go on, with the new loop. Like upstream's updatePaulaLoops(), but for any sample, and
** counted from the start of the sample: n_start moves with 9xx, so upstream can point behind the sample.
** The audio must be locked.
*/
void apiFollowLoops(const moduleSample_t *old)
{
	moduleChannel_t *ch = song->channels;
	for (int32_t i = 0; i < PAULA_VOICES; i++, ch++)
	{
		if (ch->n_start == NULL || ch->n_samplenum >= MOD_SAMPLES)
			continue;

		const moduleSample_t *s = &song->samples[ch->n_samplenum], *o = &old[ch->n_samplenum];
		if (s->loopStart == o->loopStart && s->loopLength == o->loopLength)
			continue;

		ch->n_loopstart = ch->n_wavestart = &song->sampleData[s->offset + s->loopStart];
		ch->n_replen = (uint16_t)(s->loopLength >> 1);

		const uint32_t voiceAddr = 0xDFF0A0 + (i * 16);
		paulaWritePtr(voiceAddr + 0, ch->n_loopstart);
		paulaWriteWord(voiceAddr + 4, ch->n_replen);
		setVisualsDataPtr(i, ch->n_loopstart);
		setVisualsLength(i, ch->n_replen);
	}
}

cJSON *apiFinishEdit(snapshot_t *before, const touched_t *touched, const char *label)
{
	cJSON *result = cJSON_CreateObject();
	cJSON_AddBoolToObject(result, "changed", true);
	apiAddHash(result, "previous_song_etag", apiSnapshotHash(before));

	apiHistoryPush(before, label); // may free it
	apiRefreshGui();
	apiMarkModified();

	cJSON *patterns = cJSON_AddArrayToObject(result, "patterns");
	for (int32_t i = 0; i < MAX_PATTERNS; i++)
	{
		if (touched->pattern[i])
		{
			cJSON *item = cJSON_CreateObject();
			cJSON_AddNumberToObject(item, "pattern", i);
			apiAddHash(item, "etag", apiPatternHash(i));
			cJSON_AddItemToArray(patterns, item);
		}
	}

	cJSON *samples = cJSON_AddArrayToObject(result, "samples");
	for (int32_t i = 0; i < MOD_SAMPLES; i++)
	{
		if (touched->sample[i])
			cJSON_AddItemToArray(samples, apiSampleInfo(i));
	}

	if (touched->structure)
		apiAddHash(result, "structure_etag", apiStructureHash());

	apiAddHash(result, "song_etag", apiSongHash());
	cJSON_AddItemToObject(result, "patterns_not_saved", apiLostPatterns());
	return result;
}

// ---- apply_edits ----

static bool isStandardPeriod(int32_t period)
{
	for (int32_t i = 0; i < 36; i++)
	{
		if (periodTable[i] == period)
			return true;
	}

	return false;
}

/* The two passes over the operations: first with apply = false, where only the scratch copy of the
** sample settings is written (later operations may depend on earlier ones), then for real.
*/
typedef struct pass_t
{
	bool apply;
	moduleSample_t *samples;
	touched_t *touched;
	apiError_t *err;
} pass_t;

static bool doCells(const cJSON *op, const char *path, pass_t *pass)
{
	int32_t pattern;
	if (!apiCheckKeys(op, path, pass->err, "op", "pattern", "cells", NULL) ||
		!apiGetInt(op, "pattern", path, 0, MAX_PATTERNS-1, &pattern, pass->err))
	{
		return false;
	}

	const cJSON *cells = cJSON_GetObjectItemCaseSensitive(op, "cells");
	if (!cJSON_IsArray(cells))
	{
		apiInvalid(pass->err, path, "cells must be a list");
		return false;
	}

	pass->touched->pattern[pattern] = true;

	static const struct { const char *name; int32_t min, max; } fields[6] =
	{
		{ "row", 0, MOD_ROWS-1 }, { "channel", 1, PAULA_VOICES }, { "period", 0, 856 },
		{ "sample", 0, MOD_SAMPLES }, { "command", 0, 15 }, { "parameter", 0, 255 }
	};

	int32_t index = 0;
	const cJSON *cell;
	cJSON_ArrayForEach(cell, cells)
	{
		int32_t value[6], count = 0;
		bool present[6];

		const cJSON *item;
		cJSON_ArrayForEach(item, cell)
		{
			if (count == 6)
				break;

			present[count] = !cJSON_IsNull(item);
			bool ok = present[count] ? apiIntInRange(item, fields[count].min, fields[count].max, &value[count]) : count >= 2;
			if (ok && present[count] && count == 2)
				ok = value[2] == 0 || isStandardPeriod(value[2]);

			if (!ok)
			{
				char full[64];
				snprintf(full, sizeof (full), "%s.cells[%d]", path, (int)index);
				if (count == 2)
					apiInvalid(pass->err, full, "period must be 0 or one of the 36 ProTracker periods");
				else
					apiInvalid(pass->err, full, "%s must be from %d to %d", fields[count].name, (int)fields[count].min, (int)fields[count].max);
				return false;
			}
			count++;
		}

		if (!cJSON_IsArray(cell) || count != 6 || item != NULL)
		{
			char full[64];
			snprintf(full, sizeof (full), "%s.cells[%d]", path, (int)index);
			apiInvalid(pass->err, full, "a cell is [row, channel, period, sample, command, parameter]");
			return false;
		}

		if (pass->apply)
		{
			note_t *note = &song->patterns[pattern][(value[0] * PAULA_VOICES) + (value[1]-1)];
			if (present[2]) note->period = (uint16_t)value[2];
			if (present[3]) note->sample = (uint8_t)value[3];
			if (present[4]) note->command = (uint8_t)value[4];
			if (present[5]) note->param = (uint8_t)value[5];
		}
		index++;
	}

	return true;
}

static bool doClearPattern(const cJSON *op, const char *path, pass_t *pass)
{
	int32_t pattern;
	if (!apiCheckKeys(op, path, pass->err, "op", "pattern", NULL) ||
		!apiGetInt(op, "pattern", path, 0, MAX_PATTERNS-1, &pattern, pass->err))
	{
		return false;
	}

	pass->touched->pattern[pattern] = true;
	if (pass->apply)
		memset(song->patterns[pattern], 0, API_PATTERN_CELLS * sizeof (note_t));

	return true;
}

static bool doCopyPattern(const cJSON *op, const char *path, pass_t *pass)
{
	int32_t from, to;
	if (!apiCheckKeys(op, path, pass->err, "op", "from", "to", NULL) ||
		!apiGetInt(op, "from", path, 0, MAX_PATTERNS-1, &from, pass->err) ||
		!apiGetInt(op, "to", path, 0, MAX_PATTERNS-1, &to, pass->err))
	{
		return false;
	}

	pass->touched->pattern[to] = true;
	if (pass->apply && from != to)
		memcpy(song->patterns[to], song->patterns[from], API_PATTERN_CELLS * sizeof (note_t));

	return true;
}

static bool doOrder(const cJSON *op, const char *path, pass_t *pass)
{
	if (!apiCheckKeys(op, path, pass->err, "op", "order", NULL))
		return false;

	const cJSON *order = cJSON_GetObjectItemCaseSensitive(op, "order");
	const int32_t length = cJSON_GetArraySize(order);
	if (!cJSON_IsArray(order) || length < 1 || length > 128)
	{
		apiInvalid(pass->err, path, "order must be a list of 1 to 128 pattern numbers");
		return false;
	}

	uint16_t table[128] = { 0 };
	int32_t i = 0;
	const cJSON *item;
	cJSON_ArrayForEach(item, order)
	{
		int32_t pattern;
		if (!apiIntInRange(item, 0, MAX_PATTERNS-1, &pattern))
		{
			char full[64];
			snprintf(full, sizeof (full), "%s.order[%d]", path, (int)i);
			apiInvalid(pass->err, full, "pattern numbers go from 0 to %d", MAX_PATTERNS-1);
			return false;
		}
		table[i++] = (uint16_t)pattern;
	}

	pass->touched->structure = true;
	if (pass->apply)
	{
		memcpy(song->header.patternTable, table, sizeof (table));
		song->header.songLength = (uint16_t)length;
	}

	return true;
}

static bool doTitle(const cJSON *op, const char *path, pass_t *pass)
{
	const char *title;
	if (!apiCheckKeys(op, path, pass->err, "op", "title", NULL) || !apiGetText(op, "title", path, 20, &title, pass->err))
		return false;

	pass->touched->structure = true;
	if (pass->apply)
	{
		memset(song->header.name, 0, sizeof (song->header.name));
		strcpy(song->header.name, title);
	}

	return true;
}

bool apiReadSampleSettings(const cJSON *obj, const char *path, moduleSample_t *s, apiError_t *err)
{
	if (cJSON_GetObjectItemCaseSensitive(obj, "name") != NULL)
	{
		const char *name;
		if (!apiGetText(obj, "name", path, 22, &name, err))
			return false;

		memset(s->text, 0, sizeof (s->text));
		strcpy(s->text, name);
	}

	int32_t volume = s->volume, finetune = s->fineTune, start = s->loopStart, length = s->loopLength;
	bool gotStart, gotLength;
	if (!apiGetOptInt(obj, "volume", path, 0, 64, &volume, NULL, err) ||
		!apiGetOptInt(obj, "finetune", path, -8, 7, &finetune, NULL, err) ||
		!apiGetOptInt(obj, "loop_start", path, 0, INT32_MAX/2, &start, &gotStart, err) ||
		!apiGetOptInt(obj, "loop_length", path, 2, INT32_MAX/2, &length, &gotLength, err))
	{
		return false;
	}

	if (gotStart || gotLength)
	{
		if ((start | length) & 1)
		{
			apiInvalid(err, path, "loop_start and loop_length must be even");
			return false;
		}

		const bool noLoop = start == 0 && length == 2;
		if (!noLoop && start+length > s->length)
		{
			apiInvalid(err, path, "the loop (%d + %d) reaches past the end of the sample (%d bytes)", (int)start, (int)length, (int)s->length);
			return false;
		}
	}

	s->volume = (int8_t)volume;
	s->fineTune = (uint8_t)(finetune & 0xF);
	s->loopStart = start;
	s->loopLength = length;
	return true;
}

static bool doSample(const cJSON *op, const char *path, pass_t *pass)
{
	int32_t sample;
	if (!apiCheckKeys(op, path, pass->err, "op", "sample", "name", "volume", "finetune", "loop_start", "loop_length", NULL) ||
		!apiGetInt(op, "sample", path, 1, MOD_SAMPLES, &sample, pass->err) ||
		!apiReadSampleSettings(op, path, &pass->samples[sample-1], pass->err))
	{
		return false;
	}

	pass->touched->sample[sample-1] = true;
	if (pass->apply)
		fixSampleBeep(&song->samples[sample-1]);

	return true;
}

static bool runPass(const cJSON *ops, pass_t *pass)
{
	int32_t index = 0;
	const cJSON *op;
	cJSON_ArrayForEach(op, ops)
	{
		char path[32];
		snprintf(path, sizeof (path), "ops[%d]", (int)index++);

		const cJSON *kind = cJSON_GetObjectItemCaseSensitive(op, "op");
		const char *name = cJSON_IsString(kind) ? kind->valuestring : "";

		bool ok = false;
		if (!strcmp(name, "cells")) ok = doCells(op, path, pass);
		else if (!strcmp(name, "clear_pattern")) ok = doClearPattern(op, path, pass);
		else if (!strcmp(name, "copy_pattern")) ok = doCopyPattern(op, path, pass);
		else if (!strcmp(name, "order")) ok = doOrder(op, path, pass);
		else if (!strcmp(name, "title")) ok = doTitle(op, path, pass);
		else if (!strcmp(name, "sample")) ok = doSample(op, path, pass);
		else apiInvalid(pass->err, path, "op must be cells, clear_pattern, copy_pattern, order, title or sample");

		if (!ok)
			return false;
	}

	return true;
}

static cJSON *unchanged(void)
{
	cJSON *result = cJSON_CreateObject();
	cJSON_AddBoolToObject(result, "changed", false);
	return result;
}

cJSON *apiApplyEdits(const cJSON *params, apiError_t *err)
{
	const char *label = "apply_edits";
	bool dryRun = false;

	if (!apiCheckKeys(params, "", err, "ops", "label", "expect", "dry_run", NULL) ||
		!apiGetOptBool(params, "dry_run", &dryRun, err) ||
		(cJSON_GetObjectItemCaseSensitive(params, "label") != NULL && !apiGetText(params, "label", "", 60, &label, err)))
	{
		return NULL;
	}

	const cJSON *ops = cJSON_GetObjectItemCaseSensitive(params, "ops");
	const int32_t count = cJSON_GetArraySize(ops);
	if (!cJSON_IsArray(ops) || count < 1 || count > MAX_OPS)
		return apiInvalid(err, "ops", "ops must be a list of 1 to %d operations", MAX_OPS);

	moduleSample_t scratch[MOD_SAMPLES];
	memcpy(scratch, song->samples, sizeof (scratch));

	touched_t touched;
	memset(&touched, 0, sizeof (touched));

	pass_t pass = { false, scratch, &touched, err };
	if (!runPass(ops, &pass) || !apiCheckExpect(params, err))
		return NULL;

	if (dryRun)
		return unchanged();

	memcpy(scratch, song->samples, sizeof (scratch)); // the old settings again
	const uint64_t oldHash = apiSongHash();
	snapshot_t *before = apiSnapshotTake();
	if (before == NULL)
		return NULL;

	if (touched.pattern[song->currPattern])
		saveUndo(); // the human's own undo key then takes back our change

	lockAudio();
	pass.apply = true;
	pass.samples = song->samples;
	runPass(ops, &pass); // cannot fail: the same checks just succeeded
	apiFollowLoops(scratch);
	unlockAudio();

	if (apiSongHash() == oldHash)
	{
		apiSnapshotFree(before);
		return unchanged();
	}

	return apiFinishEdit(before, &touched, label);
}

// ---- new_song ----

cJSON *apiNewSong(const cJSON *params, apiError_t *err)
{
	bool discard = false, keepSamples = false;
	if (!apiCheckKeys(params, "", err, "discard_unsaved", "keep_samples", "expect", NULL) ||
		!apiGetOptBool(params, "discard_unsaved", &discard, err) ||
		!apiGetOptBool(params, "keep_samples", &keepSamples, err))
	{
		return NULL;
	}

	if (song->modified && !discard)
		return apiFail(err, "UNSAVED", "the current song has unsaved changes");

	if (song->modified && !apiCheckExpect(params, err))
		return NULL;

	snapshot_t *before = apiSnapshotTake();
	if (before == NULL)
		return NULL;

	// as the CLEAR button does
	editor.playMode = PLAY_MODE_NORMAL;
	modStop();
	clearSong();
	if (!keepSamples)
		clearSamples();

	editor.currMode = MODE_IDLE;
	pointerSetMode(POINTER_MODE_IDLE, DO_CARRY);
	statusAllRight();
	displayMainScreen();
	apiRefreshGui();

	apiHistoryPush(before, "new_song");
	updateWindowTitle(keepSamples ? MOD_IS_MODIFIED : MOD_NOT_MODIFIED);
	return apiGetSongInfo(NULL, err);
}
