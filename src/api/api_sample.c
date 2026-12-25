/* Samples: raw data, import through upstream's loaders, export. */

#include <limits.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "api_internal.h"
#include "../pt2_askbox.h"
#include "../pt2_audio.h"
#include "../pt2_config.h"
#include "../pt2_helpers.h"
#include "../pt2_replayer.h"
#include "../pt2_sample_loader.h"
#include "../pt2_sampler.h"
#include "../pt2_visuals.h"

#define MAX_SAMPLE_FILE_BYTES (64 * 1024 * 1024)
#define EXPORT_RATE 16574 // C-3, as upstream's saveSample()

// ---- base64 ----

static const char base64Digits[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static char *encodeBase64(const uint8_t *data, size_t length)
{
	char *text = (char *)malloc(((length + 2) / 3 * 4) + 1);
	if (text == NULL)
		return NULL;

	char *p = text;
	for (size_t i = 0; i < length; i += 3)
	{
		const size_t left = length - i;
		const uint32_t bits = (data[i] << 16) | ((left > 1 ? data[i+1] : 0) << 8) | (left > 2 ? data[i+2] : 0);
		*p++ = base64Digits[bits >> 18];
		*p++ = base64Digits[(bits >> 12) & 63];
		*p++ = (left > 1) ? base64Digits[(bits >> 6) & 63] : '=';
		*p++ = (left > 2) ? base64Digits[bits & 63] : '=';
	}

	*p = '\0';
	return text;
}

static int32_t decodeBase64(const char *text, uint8_t *out, size_t maxLength) // returns the length, or -1
{
	const size_t textLength = strlen(text);
	if (textLength % 4 != 0)
		return -1;

	size_t length = 0;
	for (size_t i = 0; i < textLength; i += 4)
	{
		uint32_t bits = 0;
		int32_t padding = 0;
		for (int32_t j = 0; j < 4; j++)
		{
			const char c = text[i+j];
			const char *digit = strchr(base64Digits, c); // c is never '\0' here
			if (c == '=' && j >= 2 && i+4 == textLength)
				padding++;
			else if (digit == NULL || padding > 0)
				return -1;

			bits = (bits << 6) | ((c == '=') ? 0 : (uint32_t)(digit - base64Digits));
		}

		for (int32_t j = 0; j < 3-padding; j++)
		{
			if (length == maxLength)
				return -1;

			out[length++] = (uint8_t)(bits >> (16 - (j * 8)));
		}
	}

	return (int32_t)length;
}

// ---- raw data ----

static bool getSampleNumber(const cJSON *params, int32_t *sample, apiError_t *err)
{
	if (!apiGetInt(params, "sample", "", 1, MOD_SAMPLES, sample, err))
		return false;

	(*sample)--;
	return true;
}

cJSON *apiGetSampleData(const cJSON *params, apiError_t *err)
{
	int32_t sample, offset = 0, length;
	if (!apiCheckKeys(params, "", err, "sample", "offset", "length", NULL) || !getSampleNumber(params, &sample, err))
		return NULL;

	const moduleSample_t *s = &song->samples[sample];
	if (!apiGetOptInt(params, "offset", "", 0, s->length, &offset, NULL, err))
		return NULL;

	length = s->length - offset;
	if (!apiGetOptInt(params, "length", "", 0, s->length - offset, &length, NULL, err))
		return NULL;

	char *text = encodeBase64((const uint8_t *)&song->sampleData[s->offset + offset], length);
	if (text == NULL)
		return NULL;

	cJSON *result = cJSON_CreateObject();
	cJSON_AddStringToObject(result, "data", text);
	free(text);
	cJSON_AddNumberToObject(result, "offset", offset);
	cJSON_AddNumberToObject(result, "length", length);
	apiAddHash(result, "etag", apiSampleHash(sample));
	return result;
}

cJSON *apiSetSampleData(const cJSON *params, apiError_t *err)
{
	int32_t sample;
	if (!apiCheckKeys(params, "", err, "sample", "data", "name", "volume", "finetune", "loop_start", "loop_length", "expect", NULL) ||
		!getSampleNumber(params, &sample, err))
	{
		return NULL;
	}

	const cJSON *text = cJSON_GetObjectItemCaseSensitive(params, "data");
	if (!cJSON_IsString(text))
		return apiInvalid(err, "data", "data must be base64 text");

	uint8_t *data = (uint8_t *)calloc(config.maxSampleLength, 1);
	if (data == NULL)
		return NULL;

	const int32_t length = decodeBase64(text->valuestring, data, config.maxSampleLength);
	if (length < 2 || (length & 1))
	{
		free(data);
		return apiInvalid(err, "data", "data must be base64 of an even number of bytes, from 2 to %d", (int)config.maxSampleLength);
	}

	moduleSample_t *s = &song->samples[sample];
	moduleSample_t settings = *s; // checked against the new length before anything changes
	settings.length = length;
	settings.volume = 64;
	settings.fineTune = 0;
	settings.loopStart = 0;
	settings.loopLength = 2;

	snapshot_t *before = NULL;
	if (!apiReadSampleSettings(params, "", &settings, err) || !apiCheckExpect(params, err) || (before = apiSnapshotTake()) == NULL)
	{
		free(data);
		return NULL;
	}

	lockAudio();
	turnOffVoices();
	*s = settings;
	memcpy(&song->sampleData[s->offset], data, config.maxSampleLength);
	fixSampleBeep(s);
	unlockAudio();
	free(data);

	fillSampleRedoBuffer((int8_t)sample);

	touched_t touched;
	memset(&touched, 0, sizeof (touched));
	touched.sample[sample] = true;
	return apiFinishEdit(before, &touched, "set_sample_data");
}

// ---- import ----

typedef struct sampleFile_t
{
	uint32_t rate; // 0 = unknown
	uint32_t frames;
} sampleFile_t;

static uint32_t le16(const uint8_t *p) { return p[0] | (p[1] << 8); }
static uint32_t le32(const uint8_t *p) { return le16(p) | (le16(p+2) << 16); }
static uint32_t be16(const uint8_t *p) { return (p[0] << 8) | p[1]; }
static uint32_t be32(const uint8_t *p) { return (be16(p) << 16) | be16(p+2); }

#define LOOP_LIMIT 0x40000000 // upstream does signed arithmetic with loop positions from the file

/* Finds a chunk in a RIFF or IFF file. The last one counts, as in upstream's loaders.
** Returns false if the chunk structure does not fit the file.
*/
static bool findChunk(const uint8_t *data, size_t size, bool bigEndian, const char *id, const uint8_t **chunk, uint32_t *length)
{
	*chunk = NULL;
	*length = 0;

	size_t pos = 12;
	while (pos + 8 <= size)
	{
		const uint32_t bytes = bigEndian ? be32(&data[pos+4]) : le32(&data[pos+4]);
		if (bytes > size - pos - 8)
			return false;

		if (!memcmp(&data[pos], id, 4))
		{
			*chunk = &data[pos+8];
			*length = bytes;
		}

		pos += 8 + (size_t)bytes + (bytes & 1);
	}

	return true;
}

static const char *examineWav(const uint8_t *data, size_t size, sampleFile_t *info)
{
	const uint8_t *fmt, *body, *smpl;
	uint32_t fmtLength, bodyLength, smplLength;
	if (!findChunk(data, size, false, "fmt ", &fmt, &fmtLength) || !findChunk(data, size, false, "data", &body, &bodyLength) ||
		!findChunk(data, size, false, "smpl", &smpl, &smplLength))
	{
		return "the WAV file is cut short or damaged";
	}

	if (fmt == NULL || fmtLength < 16 || body == NULL)
		return "the WAV file has no format or no data";

	uint32_t format = le16(fmt);
	const uint32_t channels = le16(&fmt[2]), bits = le16(&fmt[14]);
	if (format == 0xFFFE && fmtLength >= 26)
		format = le16(&fmt[24]);

	const bool pcm = format == 1 && (bits == 8 || bits == 16 || bits == 24 || bits == 32);
	const bool isFloat = format == 3 && (bits == 32 || bits == 64);
	if ((!pcm && !isFloat) || channels < 1 || channels > 2)
		return "only mono or stereo WAV files with 8-32 bit integer or 32/64 bit float samples are supported";

	info->rate = le32(&fmt[4]);
	info->frames = bodyLength / (bits/8 * channels);
	if (info->rate == 0 || info->frames == 0)
		return "the WAV file is empty";

	if (isFloat) // upstream scales by the peak, which must be an ordinary number
	{
		double peak = 0.0;
		for (uint32_t i = 0; i < info->frames * channels; i++)
		{
			double value;
			if (bits == 32)
			{
				float f;
				memcpy(&f, &body[i*4], 4);
				value = f;
			}
			else
			{
				memcpy(&value, &body[i*8], 8);
			}

			if (!isfinite(value) || fabs(value) > 1e30)
				return "the WAV file contains invalid numbers";

			peak = fmax(peak, fabs(value));
		}

		if (peak > 0.0 && peak < 1e-30)
			return "the WAV file is silent";
	}

	if (smpl != NULL && smplLength >= 52 && (le32(&smpl[44]) > LOOP_LIMIT || le32(&smpl[48]) > LOOP_LIMIT))
		return "the WAV file has an impossible loop";

	return NULL;
}

static const char *examineAiff(const uint8_t *data, size_t size, sampleFile_t *info)
{
	const uint8_t *comm, *body;
	uint32_t commLength, bodyLength;
	if (!findChunk(data, size, true, "COMM", &comm, &commLength) || !findChunk(data, size, true, "SSND", &body, &bodyLength))
		return "the AIFF file is cut short or damaged";

	if (comm == NULL || commLength < 18 || body == NULL || bodyLength <= 8)
		return "the AIFF file has no format or no data";

	const uint32_t channels = be16(comm), bits = be16(&comm[6]);
	if (channels < 1 || channels > 2 || (bits != 8 && bits != 16 && bits != 32)) // 24 bits: UPSTREAM, U10
		return "only mono or stereo AIFF files with 8, 16 or 32 bits are supported; convert it to 16-bit WAV";

	const int32_t exponent = (int32_t)(be16(&comm[8]) & 0x7FFF) - 16383; // 80-bit float
	if (exponent < 8 || exponent > 20)
		return "the AIFF file has an impossible sample rate";

	info->rate = be32(&comm[10]) >> (31 - exponent);
	info->frames = (bodyLength - 8) / (bits/8 * channels);
	return (info->frames == 0) ? "the AIFF file is empty" : NULL;
}

static const char *examineIff(const uint8_t *data, size_t size, sampleFile_t *info)
{
	const uint8_t *header, *body;
	uint32_t headerLength, bodyLength;
	if (!findChunk(data, size, true, "VHDR", &header, &headerLength) || !findChunk(data, size, true, "BODY", &body, &bodyLength))
		return "the IFF file is cut short or damaged";

	if (header == NULL || headerLength < 20 || body == NULL)
		return "the IFF file has no header or no data";

	if (be32(header) > LOOP_LIMIT || be32(&header[4]) > LOOP_LIMIT)
		return "the IFF file has an impossible loop";

	info->rate = be16(&header[12]);
	info->frames = !memcmp(&data[8], "16SV", 4) ? bodyLength/2 : bodyLength;
	return (info->frames == 0) ? "the IFF file is empty" : NULL;
}

static const char *examineSample(const uint8_t *data, size_t size, bool raw, sampleFile_t *info)
{
	memset(info, 0, sizeof (*info));

	const char *problem = "not a WAV, AIFF or IFF file; use format \"raw\" for headerless signed 8-bit data";
	if (size > 16 && !memcmp(data, "RIFF", 4) && !memcmp(&data[8], "WAVE", 4))
		problem = examineWav(data, size, info);
	else if (size > 16 && !memcmp(data, "FORM", 4) && !memcmp(&data[8], "AIFF", 4))
		problem = examineAiff(data, size, info);
	else if (size > 16 && !memcmp(data, "FORM", 4) && (!memcmp(&data[8], "8SVX", 4) || !memcmp(&data[8], "16SV", 4)))
		problem = examineIff(data, size, info);
	else if (size >= 4 && !memcmp(data, "fLaC", 4))
		return "FLAC is not supported here; convert it to WAV";
	else if (raw)
	{
		info->frames = (uint32_t)size;
		return (size < 2) ? "the file is empty" : NULL;
	}

	if (problem == NULL && raw)
		return "this file has a header; leave out format \"raw\"";

	return problem;
}

cJSON *apiImportSample(const cJSON *params, apiError_t *err)
{
	char path[PATH_MAX];
	int32_t sample;
	size_t size;
	bool truncate = false;

	if (!apiCheckKeys(params, "", err, "sample", "path", "format", "downsample", "truncate", "expect", NULL) ||
		!getSampleNumber(params, &sample, err) || !apiGetOptBool(params, "truncate", &truncate, err))
	{
		return NULL;
	}

	const cJSON *format = cJSON_GetObjectItemCaseSensitive(params, "format");
	const bool raw = cJSON_IsString(format) && !strcmp(format->valuestring, "raw");
	if (format != NULL && !raw)
		return apiInvalid(err, "format", "format can only be \"raw\"; other formats are recognised by themselves");

	if (!apiResolvePath(params, false, NULL, NULL, path, err))
		return NULL;

	uint8_t *data = apiReadFile(path, MAX_SAMPLE_FILE_BYTES, &size, err);
	if (data == NULL)
		return NULL;

	sampleFile_t info;
	const char *problem = examineSample(data, size, raw, &info);
	if (problem != NULL)
	{
		free(data);
		return apiFail(err, "FORMAT", "%s", problem);
	}

	const bool canDownsample = info.rate > 22050; // upstream's rule
	bool downsample = canDownsample;
	if (!apiGetOptBool(params, "downsample", &downsample, err))
	{
		free(data);
		return NULL;
	}

	if (downsample && !canDownsample)
	{
		free(data);
		return apiInvalid(err, "downsample", "only files above 22050 Hz can be downsampled; this one has %d Hz", (int)info.rate);
	}

	const uint32_t frames = downsample ? info.frames/2 : info.frames;
	const bool tooLong = frames > (uint32_t)config.maxSampleLength;
	if (tooLong && !truncate)
	{
		free(data);
		return apiFail(err, "TOO_LARGE", "the sample would be %u bytes; a slot holds %d%s", (unsigned)frames, (int)config.maxSampleLength,
			(canDownsample && !downsample) ? " (downsampling halves it)" : "");
	}

	snapshot_t *before = NULL;
	if (apiDiskBusy(err) || !apiCheckExpect(params, err) || (before = apiSnapshotTake()) == NULL)
	{
		free(data);
		return NULL;
	}

	char name[NAME_MAX + 1], source[PATH_MAX];
	snprintf(name, sizeof (name), "%s", strrchr(path, '/') + 1);
	strcpy(source, path);
	const int fd = apiPrivateCopy(data, size, source);
	free(data);

	// upstream loads into the current sample and asks about downsampling: answer that in advance
	const int8_t oldSample = editor.currSample;
	const bool oldZero = editor.sampleZero, oldNoDownsample = config.noDownsampleOnSmpLoad;
	const int32_t oldPos = editor.samplePos;

	editor.currSample = (int8_t)sample;
	editor.sampleZero = false;
	config.noDownsampleOnSmpLoad = false;
	apiDialogAnswer(downsample ? ASKBOX_YES : ASKBOX_NO);

	const bool ok = loadSample(source, name);
	if (fd >= 0)
		close(fd);

	editor.currSample = oldSample;
	editor.sampleZero = oldZero;
	config.noDownsampleOnSmpLoad = oldNoDownsample;
	editor.samplePos = oldPos;

	if (!ok)
	{
		apiSnapshotRestore(before);
		apiSnapshotFree(before);
		statusAllRight();
		return apiFail(err, "FORMAT", "the tracker could not load the sample");
	}

	moduleSample_t *s = &song->samples[sample];
	for (int32_t i = 0; i < 22 && s->text[i] != '\0'; i++)
	{
		if (s->text[i] < ' ' || s->text[i] > '~')
			s->text[i] = ' ';
	}

	if (s->loopStart < 0 || s->loopLength < 2 || ((s->loopStart | s->loopLength) & 1) || s->loopStart+s->loopLength > s->length)
	{
		s->loopStart = 0;
		s->loopLength = 2;
	}

	touched_t touched;
	memset(&touched, 0, sizeof (touched));
	touched.sample[sample] = true;

	cJSON *result = apiFinishEdit(before, &touched, "import_sample");
	cJSON_AddItemToObject(result, "source_rate", (info.rate > 0) ? cJSON_CreateNumber(info.rate) : cJSON_CreateNull());
	cJSON_AddItemToObject(result, "sample_rate", (info.rate > 0) ? cJSON_CreateNumber(downsample ? info.rate/2.0 : info.rate) : cJSON_CreateNull());
	cJSON_AddBoolToObject(result, "truncated", tooLong);
	return result;
}

// ---- export ----

static void put(FILE *f, const char *id, int32_t numbers, ...) // a chunk id, then 32-bit little-endian numbers
{
	fwrite(id, 1, 4, f);

	va_list args;
	va_start(args, numbers);
	for (int32_t i = 0; i < numbers; i++)
	{
		const uint32_t v = va_arg(args, uint32_t);
		const uint8_t bytes[4] = { (uint8_t)v, (uint8_t)(v >> 8), (uint8_t)(v >> 16), (uint8_t)(v >> 24) };
		fwrite(bytes, 1, 4, f);
	}
	va_end(args);
}

static bool isWavName(const char *name)
{
	const size_t length = strlen(name);
	return length > 4 && !_stricmp(&name[length-4], ".wav");
}

cJSON *apiExportSample(const cJSON *params, apiError_t *err)
{
	char path[PATH_MAX], tmpPath[PATH_MAX];
	int32_t sample;
	bool overwrite = false;

	if (!apiCheckKeys(params, "", err, "sample", "path", "overwrite", NULL) || !getSampleNumber(params, &sample, err) ||
		!apiGetOptBool(params, "overwrite", &overwrite, err) ||
		!apiResolvePath(params, true, isWavName, "the name must end in .wav", path, err))
	{
		return NULL;
	}

	struct stat st;
	if (!overwrite && lstat(path, &st) == 0)
		return apiFail(err, "EXISTS", "the file exists already");

	const moduleSample_t *s = &song->samples[sample];
	if (s->length == 0)
		return apiFail(err, "NOT_FOUND", "sample %d is empty", (int)sample+1);

	apiTempName(path, tmpPath);
	unlink(tmpPath);
	FILE *f = fopen(tmpPath, "wbx");
	if (f == NULL)
		return apiFail(err, "IO", "could not write to that directory");

	// same content as upstream's saveSample(), which cannot be given a path: 8 bits, loop and volume
	const bool looped = s->loopStart+s->loopLength > 2;
	const uint32_t length = s->length, total = 36 + 8 + length + (looped ? 68 : 0) + 24;
	put(f, "RIFF", 1, total - 8);
	put(f, "WAVE", 0);
	put(f, "fmt ", 5, 16u, 1u | (1u << 16), (uint32_t)EXPORT_RATE, (uint32_t)EXPORT_RATE, 1u | (8u << 16));
	put(f, "data", 1, length);
	for (uint32_t i = 0; i < length; i++)
		fputc((uint8_t)(song->sampleData[s->offset + i] + 128), f);

	if (looped)
	{
		put(f, "smpl", 16, 60u, 0u, 0u, 1000000000u / EXPORT_RATE, 60u, 0u, 0u, 0u, 1u, 0u,
			0u, 0u, (uint32_t)s->loopStart, (uint32_t)(s->loopStart + s->loopLength - 1), 0u, 0u);
	}

	put(f, "xtra", 5, 16u, 0u, 128u | ((uint32_t)s->volume * 4 << 16), 64u, 0u);

	const bool ok = !ferror(f);
	if (fclose(f) != 0 || !ok || stat(tmpPath, &st) != 0 || st.st_size != (off_t)total)
	{
		unlink(tmpPath);
		return apiFail(err, "IO", "could not write the file");
	}

	if (!apiPublishFile(tmpPath, path, overwrite, err))
		return NULL;

	cJSON *result = cJSON_CreateObject();
	cJSON_AddStringToObject(result, "path", path);
	cJSON_AddNumberToObject(result, "bytes", total);
	return result;
}
