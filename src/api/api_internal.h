#pragma once

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "third_party/cJSON.h"
#include "../pt2_header.h"
#include "../pt2_structs.h"

#define API_VERSION 1
#define API_MAX_REQUEST (1024 * 1024)
#define API_MAX_RESPONSE (4 * 1024 * 1024)
#define API_MAX_CONNECTIONS 4
#define API_IO_TIMEOUT_MS 5000
#define API_MAX_PATTERNS_PER_READ 16
#define API_PATTERN_CELLS (MOD_ROWS * PAULA_VOICES)

typedef struct snapshot_t snapshot_t;

// ---- errors: a failing handler calls apiFail() and returns NULL ----

typedef struct apiError_t
{
	const char *code;
	char message[320];
	cJSON *data; // may be NULL
} apiError_t;

cJSON *apiFail(apiError_t *err, const char *code, const char *fmt, ...); // always returns NULL
cJSON *apiInvalid(apiError_t *err, const char *path, const char *fmt, ...); // code INVALID, always returns NULL

// ---- parameters (api.c). All return false after filling in *err ----

bool apiCheckKeys(const cJSON *obj, const char *path, apiError_t *err, ...); // NULL-terminated list of allowed keys
bool apiGetInt(const cJSON *obj, const char *key, const char *path, int32_t min, int32_t max, int32_t *out, apiError_t *err);
bool apiGetOptInt(const cJSON *obj, const char *key, const char *path, int32_t min, int32_t max, int32_t *out, bool *present, apiError_t *err);
bool apiGetOptBool(const cJSON *obj, const char *key, bool *out, apiError_t *err); // *out keeps its value if absent
bool apiGetText(const cJSON *obj, const char *key, const char *path, size_t maxLen, const char **out, apiError_t *err); // printable ASCII
bool apiIntInRange(const cJSON *item, int32_t min, int32_t max, int32_t *out);

// ---- socket (api_socket.c). The only POSIX-specific part ----

bool apiSocketOpen(void);
void apiSocketPoll(void);
void apiSocketClose(void);
char *apiHandleLine(const char *line, size_t length); // returns malloc'ed response including '\n'
char *apiErrorLine(const char *code, const char *message);
void apiLog(const char *fmt, ...);

// ---- song state (api_song.c) ----

uint64_t apiPatternHash(int32_t pattern);
uint64_t apiSampleHash(int32_t sample); // 0..30
uint64_t apiStructureHash(void); // title, length, order list
uint64_t apiSongHash(void); // everything that is saved, and patterns that are not
void apiAddHash(cJSON *obj, const char *key, uint64_t hash);
void apiAddEmptyHashes(cJSON *obj); // "empty_etags"
void apiAddText(cJSON *obj, const char *key, const char *text); // non-ASCII becomes '?'
int32_t apiPatternsSaved(void); // how many patterns modSave() writes
bool apiPatternIsEmpty(int32_t pattern);
cJSON *apiLostPatterns(void); // non-empty patterns that modSave() would leave out
bool apiCheckExpect(const cJSON *params, apiError_t *err); // the "expect" parameter
cJSON *apiSampleInfo(int32_t sample);

// ---- editing (api_edit.c) ----

typedef struct touched_t // what a request is about to change
{
	bool pattern[MAX_PATTERNS], sample[MOD_SAMPLES], structure;
} touched_t;

void apiFollowLoops(const moduleSample_t *old); // notes that sound take over changed loops; audio must be locked
void apiRefreshGui(void); // redraw everything that shows song content
void apiMarkModified(void);
bool apiReadSampleSettings(const cJSON *obj, const char *path, moduleSample_t *s, apiError_t *err); // name, volume, finetune, loop
cJSON *apiFinishEdit(snapshot_t *before, const touched_t *touched, const char *label); // records undo, returns the change report

// ---- history (api_history.c) ----

snapshot_t *apiSnapshotTake(void); // NULL if out of memory
void apiSnapshotRestore(const snapshot_t *s);
uint64_t apiSnapshotHash(const snapshot_t *s);
void apiSnapshotFree(snapshot_t *s);
void apiHistoryPush(snapshot_t *before, const char *label); // takes ownership. Call after the change was made
void apiHistoryFree(void);

// ---- files (api_file.c) ----

void apiFileInit(void); // reads PT2_MCP_ROOTS
void apiFileFree(void);
void apiAddRoots(cJSON *obj);
bool apiResolvePath(const cJSON *params, bool forWriting, bool (*nameOk)(const char *), const char *nameHelp, char *out, apiError_t *err);
bool apiPublishFile(const char *tmpPath, const char *path, bool overwrite, apiError_t *err); // tmpPath is gone afterwards
void apiTempName(const char *path, char *out); // out: PATH_MAX

int apiPrivateCopy(const uint8_t *data, size_t size, char *path); // file descriptor, or -1. path: PATH_MAX, unchanged if -1
bool apiDiskBusy(apiError_t *err); // true, with *err set, while the tracker reads a directory
uint8_t *apiReadFile(const char *path, size_t maxBytes, size_t *size, apiError_t *err); // malloc'ed, NULL on failure

// ---- rendering (api_render.c) ----

void apiRenderPoll(void);
void apiRenderEnd(void);
void apiRenderStop(void);

// ---- dispatch (api.c) ----

typedef cJSON *(*apiHandler_t)(const cJSON *params, apiError_t *err);

const char *apiBusyReason(void); // NULL if no dialog, render, text edit, etc. is in the way
void apiDialogAnswer(uint32_t answer); // what askBox() returns while the current API call runs

// handlers
cJSON *apiGetSongInfo(const cJSON *params, apiError_t *err);
cJSON *apiGetPattern(const cJSON *params, apiError_t *err);
cJSON *apiListSamples(const cJSON *params, apiError_t *err);
cJSON *apiGetPlaybackState(const cJSON *params, apiError_t *err);
cJSON *apiApplyEdits(const cJSON *params, apiError_t *err);
cJSON *apiNewSong(const cJSON *params, apiError_t *err);
cJSON *apiLoadModule(const cJSON *params, apiError_t *err);
cJSON *apiCheckModule(const cJSON *params, apiError_t *err);
cJSON *apiSaveModule(const cJSON *params, apiError_t *err);
cJSON *apiUndo(const cJSON *params, apiError_t *err);
cJSON *apiGetHistory(const cJSON *params, apiError_t *err);
cJSON *apiCreateCheckpoint(const cJSON *params, apiError_t *err);
cJSON *apiRestoreCheckpoint(const cJSON *params, apiError_t *err);
cJSON *apiDeleteCheckpoint(const cJSON *params, apiError_t *err);
cJSON *apiGetSampleData(const cJSON *params, apiError_t *err);
cJSON *apiSetSampleData(const cJSON *params, apiError_t *err);
cJSON *apiImportSample(const cJSON *params, apiError_t *err);
cJSON *apiExportSample(const cJSON *params, apiError_t *err);
cJSON *apiPlay(const cJSON *params, apiError_t *err);
cJSON *apiStopPlayback(const cJSON *params, apiError_t *err);
cJSON *apiSetPosition(const cJSON *params, apiError_t *err);
cJSON *apiSetMutes(const cJSON *params, apiError_t *err);
cJSON *apiSetTempo(const cJSON *params, apiError_t *err);
cJSON *apiStartRender(const cJSON *params, apiError_t *err);
cJSON *apiGetRenderStatus(const cJSON *params, apiError_t *err);
cJSON *apiCancelRender(const cJSON *params, apiError_t *err);
