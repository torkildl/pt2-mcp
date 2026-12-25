/* Playback state and control. Uses the tracker's own replayer. */

#include <string.h>
#include "api_internal.h"
#include "../pt2_audio.h"
#include "../pt2_mouse.h"
#include "../pt2_replayer.h"
#include "../pt2_visuals.h"

cJSON *apiGetPlaybackState(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, NULL))
		return NULL;

	/* The audio thread moves these together. Locking would reset the scopes on every read,
	** so read until two rounds agree instead.
	*/
	int32_t position, pattern, row, tries = 0;
	do
	{
		SDL_MemoryBarrierAcquire();
		position = *(volatile uint16_t *)&song->currPos;
		pattern = *(volatile uint16_t *)&song->currPattern;
		row = *(volatile int8_t *)&song->currRow;
		SDL_MemoryBarrierAcquire();
	}
	while ((position != *(volatile uint16_t *)&song->currPos || pattern != *(volatile uint16_t *)&song->currPattern ||
		row != *(volatile int8_t *)&song->currRow) && ++tries < 100);

	static const char *const modes[4] = { "idle", "edit", "play", "record" };

	cJSON *result = cJSON_CreateObject();
	cJSON_AddBoolToObject(result, "playing", editor.songPlaying && !editor.mod2WavOngoing && !editor.pat2SmpOngoing);
	cJSON_AddStringToObject(result, "mode", modes[editor.currMode & 3]);
	cJSON_AddStringToObject(result, "play_mode", (editor.playMode == PLAY_MODE_PATTERN) ? "pattern" : "song");
	cJSON_AddNumberToObject(result, "position", position);
	cJSON_AddNumberToObject(result, "pattern", pattern);
	cJSON_AddNumberToObject(result, "row", row);
	cJSON_AddNumberToObject(result, "speed", song->currSpeed);
	cJSON_AddNumberToObject(result, "tempo", song->currBPM);
	cJSON_AddStringToObject(result, "timing", (editor.timingMode == TEMPO_MODE_VBLANK) ? "vblank" : "cia");
	cJSON_AddNumberToObject(result, "seconds", editor.playbackSeconds);
	cJSON_AddNumberToObject(result, "current_sample", editor.currSample+1);
	cJSON_AddBoolToObject(result, "modified", song->modified);

	cJSON *muted = cJSON_AddArrayToObject(result, "muted");
	for (int32_t i = 0; i < PAULA_VOICES; i++)
		cJSON_AddItemToArray(muted, cJSON_CreateBool(editor.muted[i]));

	const char *busy = apiBusyReason();
	cJSON_AddItemToObject(result, "busy", (busy != NULL) ? cJSON_CreateString(busy) : cJSON_CreateNull());
	return result;
}

// ---- control ----

static bool refuseWhileRecording(const cJSON *params, apiError_t *err)
{
	bool force = false;
	if (!apiGetOptBool(params, "force", &force, err))
		return true;

	if (editor.currMode != MODE_RECORD || force)
		return false;

	apiFail(err, "BUSY", "a human is recording");
	err->data = cJSON_CreateObject();
	cJSON_AddStringToObject(err->data, "reason", "recording");
	return true;
}

cJSON *apiPlay(const cJSON *params, apiError_t *err)
{
	int32_t position = song->currPos, pattern = song->currPattern, row = 0;
	bool gotPosition, gotPattern;

	if (!apiCheckKeys(params, "", err, "mode", "position", "pattern", "row", "force", NULL))
		return NULL;

	const cJSON *mode = cJSON_GetObjectItemCaseSensitive(params, "mode");
	const bool playSong = cJSON_IsString(mode) && !strcmp(mode->valuestring, "song");
	if (!playSong && (!cJSON_IsString(mode) || strcmp(mode->valuestring, "pattern") != 0))
		return apiInvalid(err, "mode", "mode must be \"song\" or \"pattern\"");

	if (!apiGetOptInt(params, "position", "", 0, song->header.songLength-1, &position, &gotPosition, err) ||
		!apiGetOptInt(params, "pattern", "", 0, MAX_PATTERNS-1, &pattern, &gotPattern, err) ||
		!apiGetOptInt(params, "row", "", 0, MOD_ROWS-1, &row, NULL, err))
	{
		return NULL;
	}

	if (playSong ? gotPattern : gotPosition)
		return apiInvalid(err, playSong ? "pattern" : "position", "not used in this mode");

	if (refuseWhileRecording(params, err))
		return NULL;

	// as the PLAY and PATTERN buttons do
	lockAudio();
	editor.playMode = playSong ? PLAY_MODE_NORMAL : PLAY_MODE_PATTERN;
	if (playSong)
		modPlay(DONT_SET_PATTERN, (int16_t)position, (int8_t)row);
	else
		modPlay((int16_t)pattern, DONT_SET_ORDER, (int8_t)row);

	editor.currMode = MODE_PLAY;
	unlockAudio();

	pointerSetMode(POINTER_MODE_PLAY, DO_CARRY);
	statusAllRight();
	return apiGetPlaybackState(NULL, err);
}

cJSON *apiStopPlayback(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, "force", NULL) || refuseWhileRecording(params, err))
		return NULL;

	if (!editor.songPlaying && editor.currMode == MODE_EDIT) // leave a human in edit mode alone, but silence held notes
	{
		turnOffVoices();
		return apiGetPlaybackState(NULL, err);
	}

	// as the STOP button does
	lockAudio();
	editor.playMode = PLAY_MODE_NORMAL;
	modStop();
	editor.currMode = MODE_IDLE;
	unlockAudio();

	pointerSetMode(POINTER_MODE_IDLE, DO_CARRY);
	statusAllRight();
	return apiGetPlaybackState(NULL, err);
}

cJSON *apiSetPosition(const cJSON *params, apiError_t *err)
{
	int32_t position = DONT_SET_ORDER, pattern = 0, row = DONT_SET_ROW;
	bool gotPosition, gotPattern, gotRow;

	if (!apiCheckKeys(params, "", err, "position", "pattern", "row", NULL) ||
		!apiGetOptInt(params, "position", "", 0, song->header.songLength-1, &position, &gotPosition, err) ||
		!apiGetOptInt(params, "pattern", "", 0, MAX_PATTERNS-1, &pattern, &gotPattern, err) ||
		!apiGetOptInt(params, "row", "", 0, MOD_ROWS-1, &row, &gotRow, err) ||
		refuseWhileRecording(NULL, err))
	{
		return NULL;
	}

	if (!gotPosition && !gotPattern && !gotRow)
		return apiInvalid(err, "position", "give a position, a pattern or a row");

	if (gotPattern && editor.songPlaying && editor.playMode == PLAY_MODE_NORMAL)
		return apiInvalid(err, "pattern", "while the song plays, its order list decides the pattern; give a position");

	lockAudio();
	modSetPos((int16_t)position, (int16_t)row);
	if (gotPattern)
		modSetPattern((uint8_t)pattern);
	else if (gotPosition && !editor.songPlaying)
		modSetPattern((uint8_t)song->header.patternTable[position]); // show what will be heard

	unlockAudio();

	ui.updatePatternData = true;
	return apiGetPlaybackState(NULL, err);
}

cJSON *apiSetMutes(const cJSON *params, apiError_t *err)
{
	const cJSON *list = cJSON_GetObjectItemCaseSensitive(params, "muted");
	bool ok = cJSON_IsArray(list) && cJSON_GetArraySize(list) == PAULA_VOICES;

	const cJSON *item;
	cJSON_ArrayForEach(item, list)
		ok &= cJSON_IsBool(item);

	if (!apiCheckKeys(params, "", err, "muted", NULL))
		return NULL;

	if (!ok)
		return apiInvalid(err, "muted", "muted must be a list of 4 booleans");

	int32_t channel = 0;
	cJSON_ArrayForEach(item, list)
		editor.muted[channel++] = cJSON_IsTrue(item);

	renderMuteButtons();
	return apiGetPlaybackState(NULL, err);
}

cJSON *apiSetTempo(const cJSON *params, apiError_t *err)
{
	int32_t tempo = 0, speed = 0;
	bool gotTempo, gotSpeed;

	if (!apiCheckKeys(params, "", err, "tempo", "speed", NULL) ||
		!apiGetOptInt(params, "tempo", "", MIN_BPM, MAX_BPM, &tempo, &gotTempo, err) ||
		!apiGetOptInt(params, "speed", "", 1, 31, &speed, &gotSpeed, err))
	{
		return NULL;
	}

	if (!gotTempo && !gotSpeed)
		return apiInvalid(err, "tempo", "give a tempo, a speed or both");

	lockAudio();
	if (gotTempo)
		modSetTempo(tempo, true);

	if (gotSpeed)
		song->currSpeed = song->speed = speed; // unlike modSetSpeed(), keep the tick, or a playing row would be repeated

	unlockAudio();
	return apiGetPlaybackState(NULL, err);
}
