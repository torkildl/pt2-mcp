/* Reading the song. Numbers are those the tracker shows: patterns, positions and rows
** count from 0, samples and channels from 1.
*/

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "api_internal.h"

// ---- content hashes (FNV-1a, 64 bits) ----

#define HASH_START 0xCBF29CE484222325ULL

static uint64_t hashBytes(uint64_t hash, const void *data, size_t length)
{
	const uint8_t *p = (const uint8_t *)data;
	for (size_t i = 0; i < length; i++)
		hash = (hash ^ p[i]) * 0x100000001B3ULL;

	return hash;
}

static uint64_t hashInt(uint64_t hash, int32_t value)
{
	const uint8_t bytes[4] = { (uint8_t)value, (uint8_t)(value >> 8), (uint8_t)(value >> 16), (uint8_t)(value >> 24) };
	return hashBytes(hash, bytes, 4);
}

static uint64_t hashCells(const note_t *note)
{
	uint64_t hash = HASH_START;
	for (int32_t i = 0; i < API_PATTERN_CELLS; i++, note++) // field by field, note_t has padding
	{
		const uint8_t bytes[5] = { (uint8_t)note->period, (uint8_t)(note->period >> 8), note->sample, note->command, note->param };
		hash = hashBytes(hash, bytes, 5);
	}

	return hash;
}

static uint64_t hashSample(const moduleSample_t *s, const int8_t *data)
{
	uint64_t hash = hashBytes(HASH_START, s->text, strlen(s->text) + 1);
	hash = hashInt(hash, s->volume);
	hash = hashInt(hash, s->fineTune);
	hash = hashInt(hash, s->loopStart);
	hash = hashInt(hash, s->loopLength);
	hash = hashInt(hash, s->length);
	return hashBytes(hash, data, s->length);
}

static uint64_t hashStructure(const moduleHeader_t *h)
{
	uint64_t hash = hashBytes(HASH_START, h->name, strlen(h->name) + 1);
	hash = hashInt(hash, h->songLength);
	for (int32_t i = 0; i < 128; i++)
		hash = hashInt(hash, h->patternTable[i]);

	return hash;
}

uint64_t apiPatternHash(int32_t pattern)
{
	return hashCells(song->patterns[pattern]);
}

uint64_t apiSampleHash(int32_t sample)
{
	return hashSample(&song->samples[sample], &song->sampleData[song->samples[sample].offset]);
}

uint64_t apiStructureHash(void)
{
	return hashStructure(&song->header);
}

// what an empty song has (see createEmptyMod() and clearSamples())
static const note_t emptyCells[API_PATTERN_CELLS];
static const moduleSample_t emptySample = { .loopLength = 2 };
static const moduleHeader_t emptyHeader = { .songLength = 1 };

void apiAddEmptyHashes(cJSON *obj)
{
	cJSON *empty = cJSON_AddObjectToObject(obj, "empty_etags");
	apiAddHash(empty, "pattern", hashCells(emptyCells));
	apiAddHash(empty, "sample", hashSample(&emptySample, (const int8_t *)""));
	apiAddHash(empty, "structure", hashStructure(&emptyHeader));
}

uint64_t apiSongHash(void)
{
	uint64_t hash = apiStructureHash();
	for (int32_t i = 0; i < MAX_PATTERNS; i++)
	{
		const uint64_t part = apiPatternHash(i);
		hash = hashBytes(hash, &part, sizeof (part));
	}

	for (int32_t i = 0; i < MOD_SAMPLES; i++)
	{
		const uint64_t part = apiSampleHash(i);
		hash = hashBytes(hash, &part, sizeof (part));
	}

	return hash;
}

void apiAddHash(cJSON *obj, const char *key, uint64_t hash)
{
	char text[17];
	snprintf(text, sizeof (text), "%016llx", (unsigned long long)hash);
	cJSON_AddStringToObject(obj, key, text);
}

void apiAddText(cJSON *obj, const char *key, const char *text)
{
	char clean[64];
	size_t i;
	for (i = 0; text[i] != '\0' && i < sizeof (clean)-1; i++)
		clean[i] = (text[i] >= ' ' && text[i] <= '~') ? text[i] : '?';

	clean[i] = '\0';
	cJSON_AddStringToObject(obj, key, clean);
}

// ---- helpers ----

int32_t apiPatternsSaved(void) // same rule as modSave(): all 128 slots count
{
	int32_t highest = 0;
	for (int32_t i = 0; i < 128; i++)
	{
		if (song->header.patternTable[i] > highest)
			highest = song->header.patternTable[i];
	}

	return (highest >= MAX_PATTERNS) ? MAX_PATTERNS : highest+1;
}

bool apiPatternIsEmpty(int32_t pattern)
{
	const note_t *note = song->patterns[pattern];
	for (int32_t i = 0; i < API_PATTERN_CELLS; i++, note++)
	{
		if (note->period || note->sample || note->command || note->param)
			return false;
	}

	return true;
}

cJSON *apiLostPatterns(void)
{
	cJSON *lost = cJSON_CreateArray();
	for (int32_t i = apiPatternsSaved(); i < MAX_PATTERNS; i++)
	{
		if (!apiPatternIsEmpty(i))
			cJSON_AddItemToArray(lost, cJSON_CreateNumber(i));
	}

	return lost;
}

cJSON *apiSampleInfo(int32_t sample)
{
	const moduleSample_t *s = &song->samples[sample];

	cJSON *info = cJSON_CreateObject();
	cJSON_AddNumberToObject(info, "sample", sample+1);
	apiAddText(info, "name", s->text);
	cJSON_AddNumberToObject(info, "length", s->length);
	cJSON_AddNumberToObject(info, "volume", s->volume);
	cJSON_AddNumberToObject(info, "finetune", (s->fineTune & 0xF) >= 8 ? (s->fineTune & 0xF) - 16 : (s->fineTune & 0xF));
	cJSON_AddNumberToObject(info, "loop_start", s->loopStart);
	cJSON_AddNumberToObject(info, "loop_length", s->loopLength);
	cJSON_AddBoolToObject(info, "looped", s->loopStart+s->loopLength > 2);
	apiAddHash(info, "etag", apiSampleHash(sample));
	return info;
}

// ---- the "expect" parameter ----

static bool hashMatches(const cJSON *expected, uint64_t hash)
{
	char text[17];
	snprintf(text, sizeof (text), "%016llx", (unsigned long long)hash);
	return !strcmp(expected->valuestring, text);
}

static void addChanged(cJSON *changed, const char *kind, int32_t number)
{
	char text[32];
	snprintf(text, sizeof (text), (number >= 0) ? "%s %d" : "%s", kind, (int)number);
	cJSON_AddItemToArray(changed, cJSON_CreateString(text));
}

static bool checkExpectedList(const cJSON *expect, const char *key, int32_t first, int32_t last, cJSON *changed, apiError_t *err)
{
	const cJSON *list = cJSON_GetObjectItemCaseSensitive(expect, key);
	if (list != NULL && (!cJSON_IsObject(list) || cJSON_GetArraySize(list) > last-first+1)) // every entry costs a hash
	{
		apiInvalid(err, "expect", "%s must be an object of number: etag", key);
		return false;
	}

	const cJSON *item;
	cJSON_ArrayForEach(item, list)
	{
		char *end;
		const long number = strtol(item->string, &end, 10);
		if (*item->string == '\0' || *end != '\0' || number < first || number > last || !cJSON_IsString(item))
		{
			apiInvalid(err, "expect", "%s must be an object of number: etag", key);
			return false;
		}

		if (first == 0) // patterns
		{
			if (!hashMatches(item, apiPatternHash(number)))
				addChanged(changed, "pattern", number);
		}
		else
		{
			// loaded modules may give unused slots a volume; such a slot still counts as empty
			const moduleSample_t *s = &song->samples[number-1];
			const bool vacant = s->length == 0 && s->text[0] == '\0' && hashMatches(item, hashSample(&emptySample, (const int8_t *)""));

			if (!vacant && !hashMatches(item, apiSampleHash(number-1)))
				addChanged(changed, "sample", number);
		}
	}

	return true;
}

bool apiCheckExpect(const cJSON *params, apiError_t *err)
{
	const cJSON *expect = cJSON_GetObjectItemCaseSensitive(params, "expect");
	if (expect == NULL)
		return true;

	if (!cJSON_IsObject(expect))
	{
		apiInvalid(err, "expect", "expect must be an object");
		return false;
	}

	if (!apiCheckKeys(expect, "expect", err, "patterns", "samples", "structure", "song", NULL))
		return false;

	const cJSON *structure = cJSON_GetObjectItemCaseSensitive(expect, "structure");
	const cJSON *whole = cJSON_GetObjectItemCaseSensitive(expect, "song");
	if ((structure != NULL && !cJSON_IsString(structure)) || (whole != NULL && !cJSON_IsString(whole)))
	{
		apiInvalid(err, "expect", "etags are texts");
		return false;
	}

	cJSON *changed = cJSON_CreateArray();
	if (!checkExpectedList(expect, "patterns", 0, MAX_PATTERNS-1, changed, err) ||
		!checkExpectedList(expect, "samples", 1, MOD_SAMPLES, changed, err))
	{
		cJSON_Delete(changed);
		return false;
	}

	if (structure != NULL && !hashMatches(structure, apiStructureHash()))
		addChanged(changed, "structure", -1);

	if (whole != NULL && !hashMatches(whole, apiSongHash()))
		addChanged(changed, "song", -1);

	if (cJSON_GetArraySize(changed) == 0)
	{
		cJSON_Delete(changed);
		return true;
	}

	apiFail(err, "CONFLICT", "the song has changed since it was read");
	err->data = cJSON_CreateObject();
	cJSON_AddItemToObject(err->data, "changed", changed);
	return false;
}

// ---- methods ----

cJSON *apiGetSongInfo(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, NULL))
		return NULL;

	cJSON *result = cJSON_CreateObject();
	apiAddText(result, "title", song->header.name);

	const int32_t length = song->header.songLength;
	cJSON *order = cJSON_AddArrayToObject(result, "order");
	for (int32_t i = 0; i < length && i < 128; i++)
		cJSON_AddItemToArray(order, cJSON_CreateNumber(song->header.patternTable[i]));

	cJSON *patterns = cJSON_AddArrayToObject(result, "patterns");
	for (int32_t i = 0; i < MAX_PATTERNS; i++)
	{
		if (!apiPatternIsEmpty(i))
		{
			cJSON *pattern = cJSON_CreateObject();
			cJSON_AddNumberToObject(pattern, "pattern", i);
			apiAddHash(pattern, "etag", apiPatternHash(i));
			cJSON_AddItemToArray(patterns, pattern);
		}
	}

	int32_t samplesUsed = 0;
	int64_t bytes = 1084 + ((int64_t)apiPatternsSaved() * 1024);
	for (int32_t i = 0; i < MOD_SAMPLES; i++)
	{
		bytes += song->samples[i].length;
		samplesUsed += song->samples[i].length > 0;
	}

	cJSON_AddNumberToObject(result, "samples_used", samplesUsed);
	cJSON_AddNumberToObject(result, "patterns_saved", apiPatternsSaved());
	cJSON_AddItemToObject(result, "patterns_not_saved", apiLostPatterns());
	cJSON_AddNumberToObject(result, "file_bytes", (double)bytes);
	cJSON_AddBoolToObject(result, "modified", song->modified);
	apiAddHash(result, "structure_etag", apiStructureHash());
	apiAddHash(result, "song_etag", apiSongHash());
	return result;
}

static cJSON *patternCells(int32_t pattern)
{
	// at most "[4095,255,255,255]," per cell
	char *text = (char *)malloc((API_PATTERN_CELLS * 24) + 3);
	if (text == NULL)
		return NULL;

	char *p = text;
	*p++ = '[';

	const note_t *note = song->patterns[pattern];
	for (int32_t i = 0; i < API_PATTERN_CELLS; i++, note++)
		p += sprintf(p, "%s[%d,%d,%d,%d]", (i > 0) ? "," : "", note->period, note->sample, note->command, note->param);

	strcpy(p, "]");

	cJSON *raw = cJSON_CreateRaw(text);
	free(text);
	return raw;
}

cJSON *apiGetPattern(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, "patterns", NULL))
		return NULL;

	const cJSON *wanted = cJSON_GetObjectItemCaseSensitive(params, "patterns");
	const int32_t count = cJSON_GetArraySize(wanted);
	if (!cJSON_IsArray(wanted) || count < 1 || count > API_MAX_PATTERNS_PER_READ)
		return apiInvalid(err, "patterns", "patterns must be a list of 1 to %d pattern numbers", API_MAX_PATTERNS_PER_READ);

	cJSON *result = cJSON_CreateObject();
	cJSON *list = cJSON_AddArrayToObject(result, "patterns");

	int32_t i = 0;
	const cJSON *item;
	cJSON_ArrayForEach(item, wanted)
	{
		int32_t number;
		if (!apiIntInRange(item, 0, MAX_PATTERNS-1, &number))
		{
			char path[32];
			snprintf(path, sizeof (path), "patterns[%d]", (int)i);
			cJSON_Delete(result);
			return apiInvalid(err, path, "pattern numbers go from 0 to %d", MAX_PATTERNS-1);
		}

		cJSON *pattern = cJSON_CreateObject();
		cJSON_AddNumberToObject(pattern, "pattern", number);
		apiAddHash(pattern, "etag", apiPatternHash(number));
		cJSON_AddItemToObject(pattern, "cells", patternCells(number));
		cJSON_AddItemToArray(list, pattern);
		i++;
	}

	return result;
}

cJSON *apiListSamples(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, NULL))
		return NULL;

	cJSON *result = cJSON_CreateObject();
	cJSON *list = cJSON_AddArrayToObject(result, "samples");
	for (int32_t i = 0; i < MOD_SAMPLES; i++)
		cJSON_AddItemToArray(list, apiSampleInfo(i));

	return result;
}
