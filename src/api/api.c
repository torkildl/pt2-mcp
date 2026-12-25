/* Start, stop, dispatch, and parameter checking for the local JSON API (docs/API.md). */

#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "api.h"
#include "api_internal.h"
#include "../pt2_askbox.h"
#include "../pt2_audio.h"
#include "../pt2_config.h"

enum
{
	ALWAYS, // answered at any time, also while a dialog is open
	QUIET, // needs that no dialog, text field, render or sampling is in the way
	EDITABLE, // as QUIET, and no human may be recording; the song may play
	IDLE // as EDITABLE, and playback must be stopped
};

typedef struct method_t
{
	const char *name;
	apiHandler_t handler;
	int32_t needs;
} method_t;

static bool enabled, inCall;
static uint32_t dialogAnswer;

static cJSON *apiPing(const cJSON *params, apiError_t *err);
static cJSON *apiGetVersion(const cJSON *params, apiError_t *err);
static cJSON *apiGetCapabilities(const cJSON *params, apiError_t *err);

static const method_t methods[] =
{
	{ "ping", apiPing, ALWAYS },
	{ "get_version", apiGetVersion, ALWAYS },
	{ "get_capabilities", apiGetCapabilities, ALWAYS },
	{ "get_song_info", apiGetSongInfo, ALWAYS },
	{ "get_pattern", apiGetPattern, ALWAYS },
	{ "list_samples", apiListSamples, ALWAYS },
	{ "get_playback_state", apiGetPlaybackState, ALWAYS },
	{ "apply_edits", apiApplyEdits, EDITABLE },
	{ "new_song", apiNewSong, IDLE },
	{ "load_module", apiLoadModule, IDLE },
	{ "check_module", apiCheckModule, ALWAYS },
	{ "save_module", apiSaveModule, IDLE },
	{ "get_sample_data", apiGetSampleData, ALWAYS },
	{ "set_sample_data", apiSetSampleData, IDLE },
	{ "import_sample", apiImportSample, IDLE },
	{ "export_sample", apiExportSample, IDLE },
	{ "play", apiPlay, QUIET },
	{ "stop", apiStopPlayback, QUIET },
	{ "set_position", apiSetPosition, QUIET },
	{ "set_mutes", apiSetMutes, QUIET },
	{ "set_tempo", apiSetTempo, QUIET },
	{ "undo", apiUndo, EDITABLE },
	{ "get_history", apiGetHistory, ALWAYS },
	{ "create_checkpoint", apiCreateCheckpoint, EDITABLE },
	{ "restore_checkpoint", apiRestoreCheckpoint, EDITABLE },
	{ "delete_checkpoint", apiDeleteCheckpoint, ALWAYS },
	{ "start_render", apiStartRender, IDLE },
	{ "get_render_status", apiGetRenderStatus, ALWAYS },
	{ "cancel_render", apiCancelRender, ALWAYS },
};

#define NUM_METHODS (sizeof (methods) / sizeof (methods[0]))

// ---- errors ----

cJSON *apiFail(apiError_t *err, const char *code, const char *fmt, ...)
{
	va_list args;
	va_start(args, fmt);
	vsnprintf(err->message, sizeof (err->message), fmt, args);
	va_end(args);

	err->code = code;
	return NULL;
}

cJSON *apiInvalid(apiError_t *err, const char *path, const char *fmt, ...)
{
	va_list args;
	va_start(args, fmt);
	vsnprintf(err->message, sizeof (err->message), fmt, args);
	va_end(args);

	err->code = "INVALID";
	if (err->data == NULL)
		err->data = cJSON_CreateObject();

	char clean[96]; // may contain a parameter name chosen by the client, which need not be valid UTF-8
	size_t i;
	for (i = 0; path[i] != '\0' && i < sizeof (clean)-1; i++)
		clean[i] = (path[i] >= ' ' && path[i] <= '~') ? path[i] : '?';

	clean[i] = '\0';
	cJSON_AddStringToObject(err->data, "path", clean);
	return NULL;
}

// ---- parameters ----

static void joinPath(char *out, size_t size, const char *path, const char *key)
{
	snprintf(out, size, "%s%s%s", path, (path[0] != '\0') ? "." : "", key);
}

bool apiCheckKeys(const cJSON *obj, const char *path, apiError_t *err, ...)
{
	const cJSON *item;
	cJSON_ArrayForEach(item, obj)
	{
		bool known = false;

		va_list args;
		va_start(args, err);
		const char *key;
		while (!known && (key = va_arg(args, const char *)) != NULL)
			known = !strcmp(key, item->string);
		va_end(args);

		if (!known)
		{
			char full[96];
			joinPath(full, sizeof (full), path, item->string);
			apiInvalid(err, full, "unknown parameter");
			return false;
		}
	}

	return true;
}

bool apiIntInRange(const cJSON *item, int32_t min, int32_t max, int32_t *out)
{
	if (!cJSON_IsNumber(item) || !(item->valuedouble >= min && item->valuedouble <= max) || item->valuedouble != floor(item->valuedouble))
		return false;

	*out = (int32_t)item->valuedouble;
	return true;
}

bool apiGetOptInt(const cJSON *obj, const char *key, const char *path, int32_t min, int32_t max, int32_t *out, bool *present, apiError_t *err)
{
	const cJSON *item = cJSON_GetObjectItemCaseSensitive(obj, key);
	if (present != NULL)
		*present = item != NULL;

	if (item == NULL || apiIntInRange(item, min, max, out))
		return true;

	char full[96];
	joinPath(full, sizeof (full), path, key);
	apiInvalid(err, full, "%s must be an integer from %d to %d", key, (int)min, (int)max);
	return false;
}

bool apiGetInt(const cJSON *obj, const char *key, const char *path, int32_t min, int32_t max, int32_t *out, apiError_t *err)
{
	bool present;
	if (!apiGetOptInt(obj, key, path, min, max, out, &present, err))
		return false;

	if (!present)
	{
		char full[96];
		joinPath(full, sizeof (full), path, key);
		apiInvalid(err, full, "%s is missing", key);
	}

	return present;
}

bool apiGetOptBool(const cJSON *obj, const char *key, bool *out, apiError_t *err)
{
	const cJSON *item = cJSON_GetObjectItemCaseSensitive(obj, key);
	if (item == NULL)
		return true;

	if (!cJSON_IsBool(item))
	{
		apiInvalid(err, key, "%s must be true or false", key);
		return false;
	}

	*out = cJSON_IsTrue(item);
	return true;
}

bool apiGetText(const cJSON *obj, const char *key, const char *path, size_t maxLen, const char **out, apiError_t *err)
{
	char full[96];
	joinPath(full, sizeof (full), path, key);

	const cJSON *item = cJSON_GetObjectItemCaseSensitive(obj, key);
	if (!cJSON_IsString(item))
	{
		apiInvalid(err, full, "%s must be a text", key);
		return false;
	}

	if (strlen(item->valuestring) > maxLen)
	{
		apiInvalid(err, full, "%s can have at most %d characters", key, (int)maxLen);
		return false;
	}

	for (const char *c = item->valuestring; *c != '\0'; c++)
	{
		if (*c < ' ' || *c > '~')
		{
			apiInvalid(err, full, "%s can only contain printable ASCII characters", key);
			return false;
		}
	}

	*out = item->valuestring;
	return true;
}

// ---- state checks ----

const char *apiBusyReason(void)
{
	if (editor.mod2WavOngoing || editor.pat2SmpOngoing) return "rendering";
	if (ui.askBoxShown || ui.samplerVolBoxShown || ui.samplerFiltersBoxShown) return "dialog";
	if (audio.isSampling || ui.samplingBoxShown) return "sampling";
	if (ui.editTextFlag) return "text_edit";

	if (ui.sampleMarkingPos != -1 || ui.forceSampleDrag || ui.forceVolDrag || ui.forceSampleEdit ||
		ui.leftLoopPinMoving || ui.rightLoopPinMoving)
	{
		return "mouse_drag";
	}

	return NULL;
}

static bool checkState(int32_t needs, apiError_t *err)
{
	if (needs == ALWAYS)
		return true;

	const char *reason = apiBusyReason();
	if (reason == NULL && needs >= EDITABLE && editor.currMode == MODE_RECORD)
		reason = "recording";
	if (reason == NULL && needs == IDLE && editor.songPlaying)
		reason = "playing";

	if (reason == NULL)
		return true;

	apiFail(err, "BUSY", "the tracker cannot do this now (%s)", reason);
	err->data = cJSON_CreateObject();
	cJSON_AddStringToObject(err->data, "reason", reason);
	return false;
}

void apiDialogAnswer(uint32_t answer)
{
	dialogAnswer = answer;
}

bool apiAnswersDialog(uint32_t dialogType, uint32_t *returnValue)
{
	if (!inCall)
		return false;

	*returnValue = (dialogType == ASKBOX_CLEAR) ? ASKBOX_CLEAR_CANCEL : dialogAnswer;
	return true;
}

// ---- requests ----

static char *finishResponse(cJSON *response)
{
	char *text = cJSON_PrintUnformatted(response);
	cJSON_Delete(response);
	if (text == NULL)
		return NULL;

	const size_t length = strlen(text);
	if (length >= API_MAX_RESPONSE)
	{
		cJSON_free(text);
		return apiErrorLine("TOO_LARGE", "the response would be larger than 4 MiB");
	}

	char *line = (char *)realloc(text, length + 2);
	if (line == NULL)
	{
		cJSON_free(text);
		return NULL;
	}

	strcpy(&line[length], "\n");
	return line;
}

static char *errorResponse(const cJSON *id, const char *code, const char *message, cJSON *data)
{
	cJSON *response = cJSON_CreateObject();
	cJSON_AddNumberToObject(response, "v", API_VERSION);
	cJSON_AddItemToObject(response, "id", cJSON_IsNumber(id) ? cJSON_CreateNumber(id->valuedouble) : cJSON_CreateNull());

	cJSON *error = cJSON_AddObjectToObject(response, "error");
	cJSON_AddStringToObject(error, "code", code);
	cJSON_AddStringToObject(error, "message", message);
	if (data != NULL)
		cJSON_AddItemToObject(error, "data", data);

	return finishResponse(response);
}

char *apiErrorLine(const char *code, const char *message)
{
	return errorResponse(NULL, code, message, NULL);
}

static bool hasNulEscape(const char *line) // \u0000, but not \\u0000
{
	for (const char *p = strchr(line, '\\'); p != NULL; p = strchr(p, '\\'))
	{
		if (!strncmp(p, "\\u0000", 6))
			return true;

		p += (p[1] != '\0') ? 2 : 1;
	}

	return false;
}

char *apiHandleLine(const char *line, size_t length)
{
	// NUL characters would silently cut texts short
	const bool hasNul = memchr(line, '\0', length) != NULL || hasNulEscape(line);

	cJSON *request = hasNul ? NULL : cJSON_ParseWithOpts(line, NULL, true);
	if (!cJSON_IsObject(request))
	{
		cJSON_Delete(request);
		return apiErrorLine("PARSE", "not a JSON object, or nested too deeply");
	}

	apiError_t err;
	memset(&err, 0, sizeof (err));
	cJSON *result = NULL;

	const cJSON *id = cJSON_GetObjectItemCaseSensitive(request, "id");
	const cJSON *version = cJSON_GetObjectItemCaseSensitive(request, "v");
	const cJSON *name = cJSON_GetObjectItemCaseSensitive(request, "method");
	const cJSON *params = cJSON_GetObjectItemCaseSensitive(request, "params");

	int32_t number;
	if (!apiIntInRange(version, API_VERSION, API_VERSION, &number))
		apiFail(&err, "VERSION", "this tracker speaks API version %d", API_VERSION);
	else if (!apiIntInRange(id, 0, INT32_MAX, &number))
		apiInvalid(&err, "id", "id must be a non-negative integer");
	else if (!cJSON_IsString(name))
		apiInvalid(&err, "method", "method must be a text");
	else if (params != NULL && !cJSON_IsObject(params))
		apiInvalid(&err, "params", "params must be an object");
	else if (apiCheckKeys(request, "", &err, "v", "id", "method", "params", NULL))
	{
		const method_t *method = NULL;
		for (size_t i = 0; i < NUM_METHODS && method == NULL; i++)
		{
			if (!strcmp(methods[i].name, name->valuestring))
				method = &methods[i];
		}

		if (method == NULL)
		{
			apiFail(&err, "UNKNOWN_METHOD", "no such method");
		}
		else if (checkState(method->needs, &err))
		{
			dialogAnswer = ASKBOX_NO;
			inCall = true;
			result = method->handler(params, &err);
			inCall = false;

			if (result == NULL && err.code == NULL)
				apiFail(&err, "INTERNAL", "out of memory");
		}
	}

	char *response;
	if (result != NULL)
	{
		cJSON_Delete(err.data);

		cJSON *root = cJSON_CreateObject();
		cJSON_AddNumberToObject(root, "v", API_VERSION);
		cJSON_AddNumberToObject(root, "id", id->valuedouble);
		cJSON_AddItemToObject(root, "result", result);
		response = finishResponse(root);
	}
	else
	{
		response = errorResponse(id, err.code, err.message, err.data);
	}

	cJSON_Delete(request);
	return response;
}

// ---- lifecycle ----

void apiStart(void)
{
	const char *setting = getenv("PT2_MCP");
	if (setting == NULL || strcmp(setting, "1") != 0)
		return;

	apiFileInit();
	enabled = apiSocketOpen();
}

void apiPoll(void)
{
	if (enabled && !inCall)
	{
		apiRenderPoll();
		apiSocketPoll();
	}
}

/* The end of a render removes "the" dialog, so it must never be handled while askBox() is waiting for an answer:
** the user would see an ordinary screen, with a question still open behind it.
*/
void apiPollInDialog(void)
{
	if (enabled && !inCall)
		apiSocketPoll();
}

void apiEndRender(void)
{
	if (enabled)
		apiRenderEnd();
}

void apiStop(void)
{
	if (!enabled)
		return;

	enabled = false;
	apiSocketClose();
	apiRenderStop();
	apiFileFree();
	apiHistoryFree();
}

// ---- general methods ----

static cJSON *apiPing(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, NULL))
		return NULL;

	cJSON *result = cJSON_CreateObject();
	cJSON_AddBoolToObject(result, "pong", true);
	return result;
}

static cJSON *apiGetVersion(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, NULL))
		return NULL;

	cJSON *result = cJSON_CreateObject();
	cJSON_AddNumberToObject(result, "api", API_VERSION);
	cJSON_AddStringToObject(result, "tracker", PROG_VER_STR);
	cJSON_AddNumberToObject(result, "pid", getpid());
	return result;
}

static cJSON *apiGetCapabilities(const cJSON *params, apiError_t *err)
{
	if (!apiCheckKeys(params, "", err, NULL))
		return NULL;

	cJSON *result = cJSON_CreateObject();

	cJSON *names = cJSON_AddArrayToObject(result, "methods");
	for (size_t i = 0; i < NUM_METHODS; i++)
		cJSON_AddItemToArray(names, cJSON_CreateString(methods[i].name));

	cJSON *limits = cJSON_AddObjectToObject(result, "limits");
	cJSON_AddNumberToObject(limits, "request_bytes", API_MAX_REQUEST);
	cJSON_AddNumberToObject(limits, "response_bytes", API_MAX_RESPONSE);
	cJSON_AddNumberToObject(limits, "patterns", MAX_PATTERNS);
	cJSON_AddNumberToObject(limits, "patterns_per_read", API_MAX_PATTERNS_PER_READ);
	cJSON_AddNumberToObject(limits, "sample_bytes", config.maxSampleLength);

	apiAddRoots(result);
	apiAddEmptyHashes(result);
	return result;
}
