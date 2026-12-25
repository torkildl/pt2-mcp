/* Undo and checkpoints: copies of the whole song, kept in memory while the tracker runs. */

#include <stdlib.h>
#include <string.h>
#include "api_internal.h"
#include "../pt2_audio.h"
#include "../pt2_config.h"
#include "../pt2_replayer.h"
#include "../pt2_sampler.h"

#define MAX_UNDO 100
#define MAX_UNDO_BYTES (64 * 1024 * 1024)
#define MAX_CHECKPOINTS 20
#define MAX_LABEL 60

struct snapshot_t
{
	size_t bytes;
	uint64_t hash; // of the song in this snapshot
	moduleHeader_t header;
	moduleSample_t samples[MOD_SAMPLES]; // pointers and offsets in here are not restored
	note_t cells[MAX_PATTERNS][API_PATTERN_CELLS];
	int8_t data[]; // the used part of each sample, one after another
};

typedef struct entry_t
{
	int32_t id; // checkpoints only
	char label[MAX_LABEL + 1];
	uint64_t hashAfter; // undo only: the song right after the change
	snapshot_t *snapshot;
} entry_t;

static entry_t undoList[MAX_UNDO], checkpoints[MAX_CHECKPOINTS]; // oldest first
static int32_t undoCount, checkpointCount, lastCheckpointId;

snapshot_t *apiSnapshotTake(void)
{
	size_t dataLength = 0;
	for (int32_t i = 0; i < MOD_SAMPLES; i++)
		dataLength += song->samples[i].length;

	const size_t bytes = sizeof (snapshot_t) + dataLength;
	snapshot_t *s = (snapshot_t *)malloc(bytes);
	if (s == NULL)
		return NULL;

	s->bytes = bytes;
	s->hash = apiSongHash();
	s->header = song->header;
	memcpy(s->samples, song->samples, sizeof (s->samples));

	for (int32_t i = 0; i < MAX_PATTERNS; i++)
		memcpy(s->cells[i], song->patterns[i], sizeof (s->cells[i]));

	int8_t *dst = s->data;
	for (int32_t i = 0; i < MOD_SAMPLES; i++)
	{
		const int32_t length = song->samples[i].length;
		memcpy(dst, &song->sampleData[song->samples[i].offset], length);
		dst += length;
	}

	return s;
}

void apiSnapshotRestore(const snapshot_t *s)
{
	lockAudio();
	if (!editor.songPlaying)
		turnOffVoices();

	moduleSample_t replaced[MOD_SAMPLES];
	memcpy(replaced, song->samples, sizeof (replaced));

	song->header = s->header;
	for (int32_t i = 0; i < MAX_PATTERNS; i++)
		memcpy(song->patterns[i], s->cells[i], sizeof (s->cells[i]));

	bool newData[MOD_SAMPLES];
	const int8_t *src = s->data;
	for (int32_t i = 0; i < MOD_SAMPLES; i++)
	{
		moduleSample_t *dst = &song->samples[i];
		const moduleSample_t *old = &s->samples[i];

		int8_t *slot = &song->sampleData[dst->offset];
		newData[i] = dst->length != old->length || memcmp(slot, src, old->length) != 0;

		memcpy(dst->text, old->text, sizeof (dst->text));
		dst->volume = old->volume;
		dst->fineTune = old->fineTune;
		dst->length = old->length;
		dst->loopStart = old->loopStart;
		dst->loopLength = old->loopLength;

		if (newData[i]) // leave the others alone: a human can still get back bytes behind the end of a shortened sample
		{
			memcpy(slot, src, old->length);
			memset(&slot[old->length], 0, config.maxSampleLength - old->length);
		}
		src += old->length;
	}

	apiFollowLoops(replaced);
	unlockAudio();

	for (int32_t i = 0; i < MOD_SAMPLES; i++)
	{
		if (newData[i])
			fillSampleRedoBuffer((int8_t)i); // what the human's RESTORE SAMPLE goes back to
	}

	apiRefreshGui();
}

uint64_t apiSnapshotHash(const snapshot_t *s)
{
	return s->hash;
}

void apiSnapshotFree(snapshot_t *s)
{
	free(s);
}

static void dropEntry(entry_t *list, int32_t *count, int32_t index)
{
	free(list[index].snapshot);
	(*count)--;
	memmove(&list[index], &list[index+1], (*count - index) * sizeof (entry_t));
}

void apiHistoryPush(snapshot_t *before, const char *label)
{
	size_t total = before->bytes;
	for (int32_t i = 0; i < undoCount; i++)
		total += undoList[i].snapshot->bytes;

	while (undoCount > 0 && (undoCount == MAX_UNDO || total > MAX_UNDO_BYTES))
	{
		total -= undoList[0].snapshot->bytes;
		dropEntry(undoList, &undoCount, 0);
	}

	entry_t *e = &undoList[undoCount++];
	memset(e, 0, sizeof (*e));
	strncpy(e->label, label, MAX_LABEL);
	e->snapshot = before;
	e->hashAfter = apiSongHash();
}

void apiHistoryFree(void)
{
	while (undoCount > 0)
		dropEntry(undoList, &undoCount, undoCount-1);

	while (checkpointCount > 0)
		dropEntry(checkpoints, &checkpointCount, checkpointCount-1);
}

// ---- methods ----

cJSON *apiUndo(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, "expect", NULL) || !apiCheckExpect(params, err))
		return NULL;

	if (undoCount == 0)
		return apiFail(err, "NOT_FOUND", "there is nothing to undo");

	entry_t *e = &undoList[undoCount-1];
	if (apiSongHash() != e->hashAfter)
	{
		apiFail(err, "CONFLICT", "the song has been changed since \"%s\", so it cannot be undone without losing those changes", e->label);
		err->data = cJSON_CreateObject();
		cJSON_AddItemToObject(err->data, "changed", cJSON_CreateStringArray((const char *const []){ "song" }, 1));
		return NULL;
	}

	char label[MAX_LABEL + 1];
	strcpy(label, e->label);
	apiSnapshotRestore(e->snapshot);
	dropEntry(undoList, &undoCount, undoCount-1);
	apiMarkModified();

	cJSON *result = apiGetSongInfo(NULL, err);
	cJSON_AddStringToObject(result, "undone", label);
	return result;
}

static cJSON *checkpointInfo(const entry_t *e)
{
	cJSON *info = cJSON_CreateObject();
	cJSON_AddNumberToObject(info, "id", e->id);
	cJSON_AddStringToObject(info, "label", e->label);
	apiAddHash(info, "checkpoint_etag", e->snapshot->hash);
	return info;
}

cJSON *apiGetHistory(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, NULL))
		return NULL;

	cJSON *result = cJSON_CreateObject();
	cJSON *undo = cJSON_AddArrayToObject(result, "undo");
	for (int32_t i = undoCount-1; i >= 0; i--)
		cJSON_AddItemToArray(undo, cJSON_CreateString(undoList[i].label));

	cJSON *list = cJSON_AddArrayToObject(result, "checkpoints");
	for (int32_t i = 0; i < checkpointCount; i++)
		cJSON_AddItemToArray(list, checkpointInfo(&checkpoints[i]));

	return result;
}

cJSON *apiCreateCheckpoint(const cJSON *params, apiError_t *err)
{
	const char *label;
	if (!apiCheckKeys(params, "", err, "label", NULL) || !apiGetText(params, "label", "", MAX_LABEL, &label, err))
		return NULL;

	if (checkpointCount == MAX_CHECKPOINTS)
		return apiFail(err, "TOO_LARGE", "there are already %d checkpoints; delete one first", MAX_CHECKPOINTS);

	snapshot_t *s = apiSnapshotTake();
	if (s == NULL)
		return NULL;

	entry_t *e = &checkpoints[checkpointCount++];
	memset(e, 0, sizeof (*e));
	e->id = ++lastCheckpointId;
	strcpy(e->label, label);
	e->snapshot = s;
	return checkpointInfo(e);
}

static int32_t findCheckpoint(const cJSON *params, apiError_t *err)
{
	int32_t id;
	if (!apiGetInt(params, "id", "", 1, INT32_MAX, &id, err))
		return -1;

	for (int32_t i = 0; i < checkpointCount; i++)
	{
		if (checkpoints[i].id == id)
			return i;
	}

	apiFail(err, "NOT_FOUND", "there is no checkpoint %d", (int)id);
	return -1;
}

cJSON *apiRestoreCheckpoint(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, "id", "expect", NULL))
		return NULL;

	const int32_t index = findCheckpoint(params, err);
	if (index < 0 || !apiCheckExpect(params, err))
		return NULL;

	snapshot_t *before = apiSnapshotTake();
	if (before == NULL)
		return NULL;

	apiSnapshotRestore(checkpoints[index].snapshot);
	apiHistoryPush(before, "restore_checkpoint");
	apiMarkModified();
	return apiGetSongInfo(NULL, err);
}

cJSON *apiDeleteCheckpoint(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, "id", NULL))
		return NULL;

	const int32_t index = findCheckpoint(params, err);
	if (index < 0)
		return NULL;

	dropEntry(checkpoints, &checkpointCount, index);
	return apiGetHistory(NULL, err);
}
