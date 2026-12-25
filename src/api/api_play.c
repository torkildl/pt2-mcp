/* Playback state and control. Uses the tracker's own replayer. */

#include "api_internal.h"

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
