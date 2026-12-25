/* Files. All rules about what may be read and written are enforced here, not in the MCP server. */

#define _GNU_SOURCE // memfd_create()

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include "api_internal.h"
#include "../pt2_audio.h"
#include "../pt2_config.h"
#include "../pt2_helpers.h"
#include "../pt2_module_loader.h"
#include "../pt2_module_saver.h"
#include "../pt2_mouse.h"
#include "../pt2_replayer.h"
#include "../pt2_visuals.h"

#define MAX_ROOTS 16
#define MAX_MODULE_BYTES (16 * 1024 * 1024)

static char *roots[MAX_ROOTS];
static int32_t rootCount;

// ---- permitted directories ----

void apiFileInit(void)
{
	const char *list = getenv("PT2_MCP_ROOTS");
	char *copy = (list != NULL) ? strdup(list) : NULL;
	if (copy == NULL)
		return;

	for (char *save = NULL, *name = strtok_r(copy, ":", &save); name != NULL; name = strtok_r(NULL, ":", &save))
	{
		struct stat st;
		char *real = (name[0] == '/' && rootCount < MAX_ROOTS) ? realpath(name, NULL) : NULL;
		if (real != NULL && stat(real, &st) == 0 && S_ISDIR(st.st_mode))
		{
			roots[rootCount++] = real;
		}
		else
		{
			free(real);
			apiLog("ignoring \"%s\" in PT2_MCP_ROOTS: not an absolute path of an existing directory", name);
		}
	}

	free(copy);
}

void apiFileFree(void)
{
	while (rootCount > 0)
		free(roots[--rootCount]);
}

void apiAddRoots(cJSON *obj)
{
	cJSON *list = cJSON_AddArrayToObject(obj, "roots");
	for (int32_t i = 0; i < rootCount; i++)
		cJSON_AddItemToArray(list, cJSON_CreateString(roots[i]));
}

static bool insideRoots(const char *path)
{
	for (int32_t i = 0; i < rootCount; i++)
	{
		size_t length = strlen(roots[i]);
		if (length == 1) // "/"
			length = 0;

		if (!strncmp(path, roots[i], length) && path[length] == '/')
			return true;
	}

	return false;
}

static bool forbidden(apiError_t *err)
{
	apiFail(err, "FORBIDDEN", (rootCount == 0) ?
		"this tracker was started without any directory for files (PT2_MCP_ROOTS)" : "the path is outside the permitted directories");

	err->data = cJSON_CreateObject();
	apiAddRoots(err->data);
	return false;
}

bool apiResolvePath(const cJSON *params, bool forWriting, bool (*nameOk)(const char *), const char *nameHelp, char *out, apiError_t *err)
{
	const cJSON *item = cJSON_GetObjectItemCaseSensitive(params, "path");
	if (!cJSON_IsString(item) || item->valuestring[0] != '/' || strlen(item->valuestring) >= PATH_MAX)
	{
		apiInvalid(err, "path", "path must be an absolute path");
		return false;
	}

	char full[PATH_MAX];
	const char *path = item->valuestring;
	bool exists = realpath(path, full) != NULL;
	if (!exists)
	{
		// resolve the directory, and add the name
		struct stat st;
		char dir[PATH_MAX];
		strcpy(dir, path);

		char *slash = strrchr(dir, '/');
		const char *name = &path[(slash - dir) + 1];
		if (slash == dir)
			slash++; // keep the "/" of a file in the root directory

		*slash = '\0';

		if (lstat(path, &st) == 0) // a link that leads nowhere
			return forbidden(err);

		if (realpath(dir, full) == NULL)
		{
			apiFail(err, "NOT_FOUND", "the directory does not exist");
			return false;
		}

		if (!insideRoots(full))
		{
			// the directory itself may be a root
			bool isRoot = false;
			for (int32_t i = 0; i < rootCount && !isRoot; i++)
				isRoot = !strcmp(full, roots[i]);

			if (!isRoot)
				return forbidden(err);
		}

		const size_t length = strlen(full);
		if (name[0] == '\0' || !strcmp(name, ".") || !strcmp(name, "..") || length + strlen(name) + 2 > PATH_MAX)
		{
			apiInvalid(err, "path", "path must name a file");
			return false;
		}

		sprintf(&full[length], "%s%s", (full[length-1] == '/') ? "" : "/", name);
	}

	if (!insideRoots(full))
		return forbidden(err);

	struct stat st;
	if (exists && (stat(full, &st) != 0 || !S_ISREG(st.st_mode)))
	{
		apiInvalid(err, "path", "path is not an ordinary file");
		return false;
	}

	if (!exists && !forWriting)
	{
		apiFail(err, "NOT_FOUND", "there is no such file");
		return false;
	}

	if (nameOk != NULL && !nameOk(strrchr(full, '/') + 1))
	{
		apiInvalid(err, "path", "%s", nameHelp);
		return false;
	}

	strcpy(out, full);
	return true;
}

// ---- writing ----

void apiTempName(const char *path, char *out)
{
	const int32_t dirLength = (int32_t)(strrchr(path, '/') - path);
	if (snprintf(out, PATH_MAX, "%.*s/.pt2-mcp-%ld.tmp", (int)dirLength, path, (long)getpid()) >= PATH_MAX)
		out[0] = '\0'; // opening it will fail
}

bool apiPublishFile(const char *tmpPath, const char *path, bool overwrite, apiError_t *err)
{
	struct stat old;
	if (overwrite && stat(path, &old) == 0)
	{
		// rename() would replace a write-protected file without complaint, and forget the permissions of any other
		if (access(path, W_OK) != 0)
		{
			unlink(tmpPath);
			apiFail(err, "IO", "the existing file is write-protected");
			return false;
		}

		chmod(tmpPath, old.st_mode & 0777);
	}

	if (overwrite)
	{
		if (rename(tmpPath, path) == 0)
			return true;
	}
	else
	{
		// unlike rename(), link() never replaces a file that appeared in the meantime
		const bool linked = link(tmpPath, path) == 0;
		const int linkError = errno;
		if (linked)
		{
			unlink(tmpPath);
			return true;
		}

		struct stat st;
		if (linkError != EEXIST && lstat(path, &st) != 0 && rename(tmpPath, path) == 0) // file system without links
			return true;

		if (linkError == EEXIST)
		{
			unlink(tmpPath);
			apiFail(err, "EXISTS", "the file exists already");
			return false;
		}
	}

	const int error = errno;
	unlink(tmpPath);
	apiFail(err, "IO", "could not write the file: %s", strerror(error));
	return false;
}

static bool endsWith(const char *name, const char *ending)
{
	const size_t length = strlen(name), endLength = strlen(ending);
	return length > endLength && !_stricmp(&name[length-endLength], ending);
}

static bool isModuleName(const char *name)
{
	return endsWith(name, ".mod") || (!_strnicmp(name, "mod.", 4) && name[4] != '\0');
}

cJSON *apiSaveModule(const cJSON *params, apiError_t *err)
{
	char path[PATH_MAX], tmpPath[PATH_MAX];
	bool overwrite = false, allowLoss = false;

	if (!apiCheckKeys(params, "", err, "path", "overwrite", "allow_pattern_loss", NULL) ||
		!apiGetOptBool(params, "overwrite", &overwrite, err) ||
		!apiGetOptBool(params, "allow_pattern_loss", &allowLoss, err) ||
		!apiResolvePath(params, true, isModuleName, "module names must end in .mod or start with mod.", path, err))
	{
		return NULL;
	}

	struct stat st;
	if (!overwrite && lstat(path, &st) == 0)
		return apiFail(err, "EXISTS", "the file exists already");

	cJSON *lost = apiLostPatterns();
	if (cJSON_GetArraySize(lost) > 0 && !allowLoss)
	{
		apiFail(err, "PATTERN_LOSS", "some patterns are not reached by the order list and would not be saved");
		err->data = cJSON_CreateObject();
		cJSON_AddItemToObject(err->data, "patterns", lost);
		return NULL;
	}

	int64_t expected = 1084 + ((int64_t)apiPatternsSaved() * 1024);
	for (int32_t i = 0; i < MOD_SAMPLES; i++)
		expected += song->samples[i].length;

	const bool wasModified = song->modified;
	apiTempName(path, tmpPath);
	unlink(tmpPath);

	bool ok = modSave(tmpPath); // ignores write errors, so check the size
	if (ok && (stat(tmpPath, &st) != 0 || st.st_size != expected))
	{
		unlink(tmpPath);
		ok = false;
	}

	if (!ok)
		apiFail(err, "IO", "could not write to that directory");
	else
		ok = apiPublishFile(tmpPath, path, overwrite, err);

	if (!ok)
	{
		cJSON_Delete(lost);
		updateWindowTitle(wasModified);
		return NULL;
	}

	if (cJSON_GetArraySize(lost) > 0) // not everything is safe on disk, so new_song must still ask
		updateWindowTitle(MOD_IS_MODIFIED);

	cJSON *result = cJSON_CreateObject();
	cJSON_AddStringToObject(result, "path", path);
	cJSON_AddNumberToObject(result, "bytes", (double)expected);
	cJSON_AddItemToObject(result, "patterns_not_saved", lost);
	return result;
}

// ---- loading ----

uint8_t *apiReadFile(const char *path, size_t maxBytes, size_t *size, apiError_t *err)
{
	FILE *f = fopen(path, "rb");
	struct stat st;
	if (f == NULL || fstat(fileno(f), &st) != 0)
	{
		if (f != NULL)
			fclose(f);

		apiFail(err, "IO", "the file cannot be read");
		return NULL;
	}

	if ((uint64_t)st.st_size > maxBytes)
	{
		fclose(f);
		apiFail(err, "TOO_LARGE", "the file is larger than %d MiB", (int)(maxBytes >> 20));
		return NULL;
	}

	uint8_t *data = (uint8_t *)malloc(st.st_size + 1);
	const bool ok = data != NULL && fread(data, 1, st.st_size, f) == (size_t)st.st_size;
	fclose(f);
	if (!ok)
	{
		free(data);
		apiFail(err, "IO", "the file cannot be read");
		return NULL;
	}

	*size = st.st_size;
	return data;
}

/* Upstream's loaders open the file again. Give them the bytes that were checked, not what another program may have
** written in the meantime. Close the descriptor after loading. Without memfd the loader gets the file itself.
*/
int apiPrivateCopy(const uint8_t *data, size_t size, char *path)
{
#ifdef __linux__
	const int fd = memfd_create("pt2-mcp", MFD_CLOEXEC);
	if (fd < 0)
		return -1;

	size_t done = 0;
	while (done < size)
	{
		const ssize_t n = write(fd, &data[done], size - done);
		if (n <= 0)
		{
			close(fd);
			return -1;
		}
		done += n;
	}

	snprintf(path, PATH_MAX, "/proc/self/fd/%d", fd);
	return fd;
#else
	(void)data; (void)size; (void)path;
	return -1;
#endif
}

bool apiDiskBusy(apiError_t *err)
{
	if (!diskop.isFilling)
		return false;

	apiFail(err, "BUSY", "the tracker is reading a directory");
	err->data = cJSON_CreateObject();
	cJSON_AddStringToObject(err->data, "reason", "disk_op");
	return true;
}

/* Upstream's loaders trust the sizes inside the file (UPSTREAM, U2), so check them here first.
** Returns NULL if the module can be loaded, otherwise what is wrong. facts may be NULL. *samplesTooLong counts samples
** that the loader would cut off.
*/
static const char *examineModule(const uint8_t *data, size_t size, cJSON *facts, int32_t *samplesTooLong)
{
	*samplesTooLong = 0;
	if (size >= 4 && (!memcmp(data, "PP20", 4) || !memcmp(data, "PX20", 4) || !memcmp(data, "XPKF", 4)))
		return "packed modules are not supported here; the user can load it in the tracker";

	if (size < 1084+1024)
		return "too short to be a module";

	static const char *const signatures[] = { "M.K.", "M!K!", "NSMS", "LARD", "PATT", "FLT4", "N.T.", "M&K!", "FEST", "1CHN", "2CHN", "3CHN", "4CHN" };
	const uint8_t *id = &data[1080];
	int32_t channels = 0;
	for (size_t i = 0; i < sizeof (signatures) / sizeof (signatures[0]); i++)
	{
		if (!memcmp(id, signatures[i], 4))
			channels = (id[0] >= '1' && id[0] <= '4') ? id[0] - '0' : 4;
	}

	if (channels == 0)
		return "not a 4-channel module with 31 samples";

	const int32_t length = data[950];
	if (length < 1 || length > 128)
		return "the song length is not from 1 to 128";

	int32_t patterns = 0;
	for (int32_t i = 0; i < 128; i++)
	{
		if (data[952+i] >= patterns)
			patterns = data[952+i] + 1;
	}

	if (patterns > MAX_PATTERNS)
		return "it uses pattern numbers above 99";

	int32_t samples = 0, tooLong = 0;
	uint64_t needed = 1084 + ((uint64_t)patterns * MOD_ROWS * 4 * channels);
	for (int32_t i = 0; i < MOD_SAMPLES; i++)
	{
		const uint8_t *header = &data[20 + (i * 30) + 22];
		const int32_t bytes = ((header[0] << 8) | header[1]) * 2;
		needed += bytes;
		samples += bytes > 0;
		tooLong += bytes > config.maxSampleLength;
	}

	*samplesTooLong = tooLong;
	if (facts != NULL)
	{
		char title[21];
		memcpy(title, data, 20);
		title[20] = '\0';
		apiAddText(facts, "title", title);
		cJSON_AddNumberToObject(facts, "length", length);
		cJSON_AddNumberToObject(facts, "patterns", patterns);
		cJSON_AddNumberToObject(facts, "samples_used", samples);
		cJSON_AddNumberToObject(facts, "channels", channels);
		cJSON_AddNumberToObject(facts, "file_bytes", (double)size);
		cJSON_AddNumberToObject(facts, "expected_bytes", (double)needed);
		cJSON_AddNumberToObject(facts, "samples_too_long", tooLong);
	}

	if (size < needed)
		return "the file is cut short";

	return NULL;
}

cJSON *apiCheckModule(const cJSON *params, apiError_t *err)
{
	char path[PATH_MAX];
	size_t size;
	if (!apiCheckKeys(params, "", err, "path", NULL) || !apiResolvePath(params, false, NULL, NULL, path, err))
		return NULL;

	uint8_t *data = apiReadFile(path, MAX_MODULE_BYTES, &size, err);
	if (data == NULL)
		return NULL;

	cJSON *result = cJSON_CreateObject();
	int32_t tooLong;
	const char *problem = examineModule(data, size, result, &tooLong);
	free(data);

	char text[128];
	if (problem == NULL && tooLong > 0)
	{
		snprintf(text, sizeof (text), "%d samples are longer than %d bytes and would be cut off", (int)tooLong, (int)config.maxSampleLength);
		problem = text;
	}

	cJSON_AddBoolToObject(result, "valid", problem == NULL);
	cJSON *problems = cJSON_AddArrayToObject(result, "problems");
	if (problem != NULL)
		cJSON_AddItemToArray(problems, cJSON_CreateString(problem));

	return result;
}

cJSON *apiLoadModule(const cJSON *params, apiError_t *err)
{
	char path[PATH_MAX];
	size_t size;
	bool discard = false, truncate = false;

	if (!apiCheckKeys(params, "", err, "path", "discard_unsaved", "truncate", "expect", NULL) ||
		!apiGetOptBool(params, "truncate", &truncate, err) ||
		!apiGetOptBool(params, "discard_unsaved", &discard, err) ||
		!apiResolvePath(params, false, NULL, NULL, path, err))
	{
		return NULL;
	}

	if (song->modified && !discard)
		return apiFail(err, "UNSAVED", "the current song has unsaved changes");

	if (song->modified && !apiCheckExpect(params, err))
		return NULL;

	uint8_t *data = apiReadFile(path, MAX_MODULE_BYTES, &size, err);
	if (data == NULL)
		return NULL;

	int32_t tooLong;
	const char *problem = examineModule(data, size, NULL, &tooLong);
	snapshot_t *before = NULL;
	if (problem != NULL)
		apiFail(err, "FORMAT", "%s", problem);
	else if (tooLong > 0 && !truncate)
		apiFail(err, "TOO_LARGE", "%d samples are longer than %d bytes and would be cut off", (int)tooLong, (int)config.maxSampleLength);
	else
		before = apiSnapshotTake();

	if (before == NULL)
	{
		free(data);
		return NULL;
	}

	const int fd = apiPrivateCopy(data, size, path);
	free(data);
	module_t *newSong = modLoad(path);
	if (fd >= 0)
		close(fd);

	if (newSong == NULL)
	{
		apiSnapshotFree(before);
		statusAllRight();
		return apiFail(err, "FORMAT", "the tracker could not load the module");
	}

	// as loadDroppedFile() does
	lockAudio();
	modStop();
	modFree();
	song = newSong;
	setupLoadedMod();
	song->loaded = true;
	unlockAudio();

	editor.playMode = PLAY_MODE_NORMAL;
	editor.currMode = MODE_IDLE;
	editor.songPlaying = false;
	pointerSetMode(POINTER_MODE_IDLE, DO_CARRY);
	statusAllRight();
	displayMainScreen();

	apiHistoryPush(before, "load_module");
	return apiGetSongInfo(NULL, err);
}
