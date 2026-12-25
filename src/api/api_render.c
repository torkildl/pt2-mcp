/* WAV rendering with upstream's MOD2WAV. Upstream renders in its own thread; everything here runs on the
** main thread and follows the render from apiPoll().
*/

#include <stdio.h>
#include <string.h>
#include <limits.h>
#include <sys/stat.h>
#include <unistd.h>
#include <SDL2/SDL.h>
#include "api_internal.h"
#include "../pt2_config.h"
#include "../pt2_helpers.h"
#include "../pt2_mod2wav.h"
#include "../pt2_visuals.h"

#define WAV_HEADER_BYTES 44
#define FRAME_BYTES 4 // 16-bit stereo
#define MAX_PRECHECK_ROWS 1000000

static struct
{
	const char *state; // idle, running, done, failed or cancelled
	char path[PATH_MAX], tmpPath[PATH_MAX], message[320];
	bool overwrite, cancel, tooLong, wasModified, oldFadeOut;
	int8_t oldFadeSeconds, oldLoops;
	int32_t maxSeconds;
	double seconds;
	snapshot_t *before;
} render = { .state = "idle" };

static bool isWavName(const char *name)
{
	const size_t length = strlen(name);
	return length > 4 && strcasecmp(&name[length-4], ".wav") == 0;
}

static double secondsWritten(int64_t *bytes)
{
	struct stat st;
	*bytes = (stat(render.tmpPath, &st) == 0) ? (int64_t)st.st_size : 0;

	const int64_t frames = (*bytes > WAV_HEADER_BYTES) ? (*bytes - WAV_HEADER_BYTES) / FRAME_BYTES : 0;
	return (double)frames / config.mod2WavOutputFreq;
}

/* Upstream follows the song once on the main thread to count its rows, without any limit, and indexes a table
** with the target of Bxx (UPSTREAM, U3). Do the same walk here with limits. Must follow calcMod2WavTotalRows().
*/
static const char *findRenderProblem(int32_t loops)
{
	static bool visited[128 * MOD_ROWS];
	int32_t start[PAULA_VOICES] = { 0 }, count[PAULA_VOICES] = { 0 };
	int32_t pos = 0, row = 0, breakRow = 0;
	bool jump = false, loopBack = false;

	// the replayer can reach rows in another order than the walk below, so look at every pattern in use
	for (int32_t i = 0; i < song->header.songLength; i++)
	{
		const note_t *note = song->patterns[MIN(song->header.patternTable[i], MAX_PATTERNS-1)];
		for (int32_t r = 0; r < MOD_ROWS; r++)
		{
			bool wild = false;
			for (int32_t ch = 0; ch < PAULA_VOICES; ch++, note++)
			{
				if (note->command == 0xB)
					wild = note->param == 0 || note->param > 128;
				else if (wild && note->command == 0xE && (note->param >> 4) == 6 && (note->param & 15) > 0)
					return "a row has a Bxx jump out of range before an E6x loop, which the renderer cannot handle";
			}
		}
	}

	memset(visited, 0, sizeof (visited));
	for (int32_t rows = 0; rows < MAX_PRECHECK_ROWS; rows++)
	{
		bool end = false;
		visited[(pos * MOD_ROWS) + row] = true;

		int32_t loopPos = pos; // where upstream would write; stays in range because of the check above
		int32_t nextPos = pos;
		const note_t *note = &song->patterns[MIN(song->header.patternTable[pos], MAX_PATTERNS-1)][row * PAULA_VOICES];
		for (int32_t ch = 0; ch < PAULA_VOICES; ch++, note++)
		{
			if (note->command == 0xB)
			{
				nextPos = loopPos = note->param - 1;
				breakRow = 0;
				jump = true;
			}
			else if (note->command == 0xD)
			{
				breakRow = ((note->param >> 4) * 10) + (note->param & 15);
				if (breakRow > 63)
					breakRow = 0;
				jump = true;
			}
			else if (note->command == 0xF && note->param == 0)
			{
				if (--loops < 0)
					return NULL;
				memset(visited, 0, sizeof (visited));
			}
			else if (note->command == 0xE && (note->param >> 4) == 6)
			{
				const int32_t times = note->param & 15;
				if (times == 0)
				{
					start[ch] = row;
					continue;
				}

				if (count[ch] == 0)
					count[ch] = times;
				else if (--count[ch] == 0)
					continue;

				breakRow = start[ch];
				loopBack = true;
				for (int32_t r = breakRow; r <= row; r++)
					visited[(loopPos * MOD_ROWS) + r] = false;
			}
		}

		pos = nextPos;
		row++;

		if (loopBack)
		{
			row = breakRow;
			breakRow = 0;
			loopBack = false;
		}

		if (row >= MOD_ROWS || jump)
		{
			row = breakRow;
			breakRow = 0;
			jump = false;

			pos = (pos + 1) & 127;
			if (pos >= song->header.songLength)
			{
				pos = 0;
				end = true;
			}
		}

		if (end)
		{
			if (--loops < 0)
				return NULL;
			memset(visited, 0, sizeof (visited));
		}

		if (visited[(pos * MOD_ROWS) + row])
		{
			if (--loops < 0)
				return NULL;
			memset(visited, 0, sizeof (visited));
		}
	}

	return "the song never ends, because of its pattern loops and jumps";
}

static cJSON *renderStatus(void)
{
	cJSON *result = cJSON_CreateObject();
	cJSON_AddStringToObject(result, "state", render.state);
	if (strcmp(render.state, "idle") == 0)
		return result;

	const bool running = strcmp(render.state, "running") == 0;
	int64_t bytes;
	if (running)
	{
		const int32_t percent = (song->rowsInTotal > 0) ? (int32_t)((song->rowsCounter * 100ULL) / song->rowsInTotal) : 0;
		cJSON_AddNumberToObject(result, "percent", MIN(percent, 99));
	}

	cJSON_AddStringToObject(result, "path", render.path);
	cJSON_AddNumberToObject(result, "seconds", running ? secondsWritten(&bytes) : render.seconds);
	cJSON_AddNumberToObject(result, "sample_rate", config.mod2WavOutputFreq);
	if (render.message[0] != '\0')
		cJSON_AddStringToObject(result, "message", render.message);
	return result;
}

static void finishRender(void)
{
	editor.mod2WavFadeOut = render.oldFadeOut;
	editor.mod2WavFadeOutSeconds = render.oldFadeSeconds;
	editor.mod2WavNumLoops = render.oldLoops;

	// EFx and E8x change sample data while they play
	if (apiSongHash() != apiSnapshotHash(render.before))
		apiSnapshotRestore(render.before);
	updateWindowTitle(render.wasModified);
	apiSnapshotFree(render.before);
	render.before = NULL;

	int64_t bytes;
	render.seconds = secondsWritten(&bytes);

	if (render.tooLong)
	{
		render.state = "failed";
		snprintf(render.message, sizeof (render.message), "stopped: the song is longer than max_seconds (%d)", render.maxSeconds);
	}
	else if (render.cancel || editor.abortMod2Wav) // by a client, or by the human with the CANCEL button
	{
		render.state = "cancelled";
	}
	else
	{
		// upstream ignores write errors, but counts what it meant to write in the header
		uint8_t header[WAV_HEADER_BYTES] = { 0 };
		FILE *f = fopen(render.tmpPath, "rb");
		const bool gotHeader = f != NULL && fread(header, 1, sizeof (header), f) == sizeof (header);
		if (f != NULL)
			fclose(f);

		const uint32_t dataBytes = header[40] | (header[41] << 8) | (header[42] << 16) | ((uint32_t)header[43] << 24);
		apiError_t err = { 0 };
		if (!gotHeader || bytes != (int64_t)dataBytes + WAV_HEADER_BYTES)
		{
			render.state = "failed";
			strcpy(render.message, "the file could not be written completely (is the disk full, or was it deleted?)");
		}
		else if (!apiPublishFile(render.tmpPath, render.path, render.overwrite, &err))
		{
			render.state = "failed";
			snprintf(render.message, sizeof (render.message), "%s", err.message);
			cJSON_Delete(err.data);
		}
		else
		{
			render.state = "done";
		}
	}

	unlink(render.tmpPath); // already gone if published
}

void apiRenderPoll(void)
{
	/* When a render is cancelled, upstream's thread clears mod2WavOngoing itself, and the main loop then skips the
	** clean-up: the dialog stays and the mixer keeps the render's sample rate (UPSTREAM, U4). Let it run.
	*/
	if (!editor.mod2WavOngoing && ui.mod2WavFinished)
	{
		editor.mod2WavOngoing = true;
		ui.updateMod2WavDialog = true;
		return;
	}

	if (render.before == NULL)
		return;

	if (!editor.mod2WavOngoing)
	{
		finishRender();
		return;
	}

	int64_t bytes;
	if (!editor.abortMod2Wav && secondsWritten(&bytes) > render.maxSeconds)
		render.tooLong = editor.abortMod2Wav = true;
}

/* Upstream's own wait before quitting has two defects (UPSTREAM, U4 and U11): the clean-up is left undone, and it
** waits forever if the render finished by itself since the last frame.
*/
void apiRenderEnd(void)
{
	if (!editor.mod2WavOngoing && !ui.mod2WavFinished)
		return;

	if (!ui.mod2WavFinished) // a complete file is kept
		editor.abortMod2Wav = true;

	while (!ui.mod2WavFinished)
		SDL_Delay(5);

	// the thread clears mod2WavOngoing as its very last act, unless it looked at abortMod2Wav before we set it
	for (int32_t i = 0; i < 20 && editor.abortMod2Wav && editor.mod2WavOngoing; i++)
		SDL_Delay(5);

	editor.mod2WavOngoing = true;
	ui.updateMod2WavDialog = true;
	updateMod2WavDialog();

	if (render.before != NULL)
		finishRender();
}

void apiRenderStop(void) // the program is about to exit
{
	if (render.before == NULL)
		return;

	if (editor.mod2WavOngoing)
	{
		editor.abortMod2Wav = true;
		for (int32_t i = 0; i < 1000 && !ui.mod2WavFinished; i++)
			SDL_Delay(5);
	}

	unlink(render.tmpPath);
	apiSnapshotFree(render.before);
	render.before = NULL;
}

cJSON *apiStartRender(const cJSON *params, apiError_t *err)
{
	char path[PATH_MAX];
	bool overwrite = false, present;
	int32_t loops = 0, fadeSeconds = 0, maxSeconds = 600;

	if (!apiCheckKeys(params, "", err, "path", "overwrite", "loops", "fade_seconds", "max_seconds", NULL) ||
		!apiGetOptBool(params, "overwrite", &overwrite, err) ||
		!apiGetOptInt(params, "loops", "", 0, 50, &loops, &present, err) ||
		!apiGetOptInt(params, "fade_seconds", "", 0, 60, &fadeSeconds, &present, err) ||
		!apiGetOptInt(params, "max_seconds", "", 1, 3600, &maxSeconds, &present, err) ||
		!apiResolvePath(params, true, isWavName, "the name must end in .wav", path, err))
	{
		return NULL;
	}

	struct stat st;
	if (!overwrite && lstat(path, &st) == 0)
		return apiFail(err, "EXISTS", "the file exists already");

	if (apiDiskBusy(err)) // upstream may change directory, which a scan depends on
		return NULL;

	const char *problem = findRenderProblem(loops);
	if (problem != NULL)
		return apiFail(err, "UNSUPPORTED", "%s", problem);

	snapshot_t *before = apiSnapshotTake();
	if (before == NULL)
		return NULL;

	strcpy(render.path, path);
	apiTempName(path, render.tmpPath);
	unlink(render.tmpPath); // otherwise upstream would ask whether to overwrite it
	render.message[0] = '\0';
	render.overwrite = overwrite;
	render.cancel = render.tooLong = false;
	render.maxSeconds = maxSeconds;
	render.wasModified = song->modified;
	render.oldFadeOut = editor.mod2WavFadeOut;
	render.oldFadeSeconds = editor.mod2WavFadeOutSeconds;
	render.oldLoops = editor.mod2WavNumLoops;

	editor.mod2WavFadeOut = fadeSeconds > 0;
	editor.mod2WavFadeOutSeconds = (int8_t)fadeSeconds;
	editor.mod2WavNumLoops = (int8_t)loops;

	if (!mod2WavRender(render.tmpPath))
	{
		editor.mod2WavFadeOut = render.oldFadeOut;
		editor.mod2WavFadeOutSeconds = render.oldFadeSeconds;
		editor.mod2WavNumLoops = render.oldLoops;
		unlink(render.tmpPath);
		apiSnapshotFree(before);
		render.state = "idle";
		return apiFail(err, "IO", "could not write to that directory");
	}

	render.before = before;
	render.state = "running";
	return renderStatus();
}

cJSON *apiGetRenderStatus(const cJSON *params, apiError_t *err)
{
	return apiCheckKeys(params, "", err, NULL) ? renderStatus() : NULL;
}

cJSON *apiCancelRender(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, NULL))
		return NULL;

	if (render.before != NULL)
		render.cancel = editor.abortMod2Wav = true;
	return renderStatus();
}
