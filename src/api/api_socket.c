/* Private Unix domain socket, one JSON object per line. Everything is non-blocking and
** runs on the main thread, called once per video frame.
*/
#define _GNU_SOURCE // struct ucred

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#include "api_internal.h"

typedef struct connection_t
{
	int fd; // -1 = unused
	bool eof, closeAfterWrite;
	char *in, *out;
	size_t inLen, inSize, outLen, outPos;
	uint32_t lineStart, writeStart; // SDL ticks
} connection_t;

static int listenFd = -1;
static char socketPath[sizeof (((struct sockaddr_un *)0)->sun_path)];
static connection_t connections[API_MAX_CONNECTIONS];

void apiLog(const char *fmt, ...)
{
	va_list args;
	va_start(args, fmt);
	fputs("pt2-mcp: ", stderr);
	vfprintf(stderr, fmt, args);
	fputc('\n', stderr);
	va_end(args);
}

static bool setNonBlocking(int fd)
{
	return fcntl(fd, F_SETFD, FD_CLOEXEC) == 0 && fcntl(fd, F_SETFL, O_NONBLOCK) == 0;
}

static bool peerIsUs(int fd)
{
#ifdef __linux__
	struct ucred cred;
	socklen_t len = sizeof (cred);
	return getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &len) == 0 && cred.uid == getuid();
#else
	uid_t uid; gid_t gid;
	return getpeereid(fd, &uid, &gid) == 0 && uid == getuid();
#endif
}

static bool fillAddress(struct sockaddr_un *addr, const char *path)
{
	memset(addr, 0, sizeof (*addr));
	addr->sun_family = AF_UNIX;
	if (strlen(path) >= sizeof (addr->sun_path))
		return false;

	strcpy(addr->sun_path, path);
	return true;
}

// Removes the socket if it is ours and nobody listens. Returns true if the path is free afterwards.
static bool removeStaleSocket(const char *path)
{
	struct stat st;
	if (lstat(path, &st) != 0)
		return errno == ENOENT;

	struct sockaddr_un addr;
	if (!S_ISSOCK(st.st_mode) || st.st_uid != getuid() || !fillAddress(&addr, path))
		return false;

	int fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (fd < 0)
		return false;

	fcntl(fd, F_SETFL, O_NONBLOCK); // a full backlog must not block us
	const bool dead = connect(fd, (struct sockaddr *)&addr, sizeof (addr)) != 0 && errno == ECONNREFUSED;
	close(fd);

	return dead && unlink(path) == 0;
}

static bool chooseDefaultPath(void)
{
	char dir[96];

	const char *runtime = getenv("XDG_RUNTIME_DIR");
	int len;
	if (runtime != NULL && runtime[0] == '/')
		len = snprintf(dir, sizeof (dir), "%s/pt2-mcp", runtime);
	else
		len = snprintf(dir, sizeof (dir), "/tmp/pt2-mcp-%ld", (long)getuid());

	if (len < 0 || len >= (int)sizeof (dir))
	{
		apiLog("the socket directory name is too long; set PT2_MCP_SOCKET");
		return false;
	}

	struct stat st;
	if (mkdir(dir, 0700) != 0 && errno != EEXIST)
	{
		apiLog("cannot create %s: %s", dir, strerror(errno));
		return false;
	}

	if (lstat(dir, &st) != 0 || !S_ISDIR(st.st_mode) || st.st_uid != getuid() || (st.st_mode & 077) != 0)
	{
		apiLog("%s is not a private directory of this user", dir);
		return false;
	}

	// clean up after trackers that crashed
	DIR *d = opendir(dir);
	if (d != NULL)
	{
		struct dirent *entry;
		while ((entry = readdir(d)) != NULL)
		{
			char path[sizeof (dir) + sizeof (entry->d_name) + 1];
			const size_t nameLen = strlen(entry->d_name);
			if (nameLen > 5 && !strcmp(&entry->d_name[nameLen-5], ".sock"))
			{
				snprintf(path, sizeof (path), "%s/%s", dir, entry->d_name);
				removeStaleSocket(path);
			}
		}
		closedir(d);
	}

	len = snprintf(socketPath, sizeof (socketPath), "%s/%ld.sock", dir, (long)getpid());
	return len > 0 && len < (int)sizeof (socketPath);
}

bool apiSocketOpen(void)
{
	for (int32_t i = 0; i < API_MAX_CONNECTIONS; i++)
		connections[i].fd = -1;

	const char *wanted = getenv("PT2_MCP_SOCKET");
	if (wanted != NULL && wanted[0] != '\0')
	{
		if (wanted[0] != '/' || strlen(wanted) >= sizeof (socketPath))
		{
			apiLog("PT2_MCP_SOCKET must be an absolute path of at most %d characters", (int)sizeof (socketPath) - 1);
			return false;
		}
		strcpy(socketPath, wanted);
	}
	else if (!chooseDefaultPath())
	{
		return false;
	}

	if (!removeStaleSocket(socketPath))
	{
		apiLog("%s is in use", socketPath);
		return false;
	}

	struct sockaddr_un addr;
	fillAddress(&addr, socketPath);

	listenFd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (listenFd < 0)
	{
		apiLog("cannot create a socket: %s", strerror(errno));
		return false;
	}

	const mode_t oldMask = umask(0177); // the socket is created with mode 0600
	const bool bound = bind(listenFd, (struct sockaddr *)&addr, sizeof (addr)) == 0;
	umask(oldMask);

	if (!bound || !setNonBlocking(listenFd) || listen(listenFd, API_MAX_CONNECTIONS) != 0)
	{
		apiLog("cannot listen on %s: %s", socketPath, strerror(errno));
		if (bound)
			unlink(socketPath);

		close(listenFd);
		listenFd = -1;
		return false;
	}

	apiLog("listening on %s", socketPath);
	return true;
}

static void closeConnection(connection_t *c)
{
	close(c->fd);
	free(c->in);
	free(c->out);
	memset(c, 0, sizeof (*c));
	c->fd = -1;
}

void apiSocketClose(void)
{
	if (listenFd < 0)
		return;

	for (int32_t i = 0; i < API_MAX_CONNECTIONS; i++)
	{
		if (connections[i].fd >= 0)
			closeConnection(&connections[i]);
	}

	close(listenFd);
	listenFd = -1;
	unlink(socketPath);
}

static void acceptConnections(void)
{
	for (int32_t n = 0; n < API_MAX_CONNECTIONS; n++) // bounded work per frame
	{
		const int fd = accept(listenFd, NULL, NULL);
		if (fd < 0)
			return;

		if (!peerIsUs(fd) || !setNonBlocking(fd))
		{
			close(fd);
			continue;
		}

		connection_t *c = NULL;
		for (int32_t i = 0; i < API_MAX_CONNECTIONS && c == NULL; i++)
		{
			if (connections[i].fd < 0)
				c = &connections[i];
		}

		if (c == NULL)
		{
			char *line = apiErrorLine("BUSY", "too many connections");
			if (line != NULL)
			{
				if (send(fd, line, strlen(line), MSG_NOSIGNAL) < 0) { /* the peer is gone; we close anyway */ }
				free(line);
			}
			close(fd);
			continue;
		}

		c->fd = fd;
	}
}

static bool growInput(connection_t *c)
{
	if (c->inLen < c->inSize)
		return true;

	size_t newSize = (c->inSize == 0) ? 4096 : c->inSize * 2;
	if (newSize > API_MAX_REQUEST+1)
		newSize = API_MAX_REQUEST+1;

	if (newSize == c->inSize)
		return false;

	char *in = (char *)realloc(c->in, newSize);
	if (in == NULL)
		return false;

	c->in = in;
	c->inSize = newSize;
	return true;
}

static void queueOutput(connection_t *c, char *line, bool closeAfter)
{
	if (line == NULL)
	{
		closeConnection(c);
		return;
	}

	c->out = line;
	c->outLen = strlen(line);
	c->outPos = 0;
	c->writeStart = SDL_GetTicks();
	c->closeAfterWrite = closeAfter;
}

static void pollConnection(connection_t *c) // handles at most one request
{
	if (c->out == NULL)
	{
		// read what is there, up to the size limit
		while (!c->eof && growInput(c))
		{
			const ssize_t n = recv(c->fd, &c->in[c->inLen], c->inSize - c->inLen, 0);
			if (n > 0)
			{
				if (c->inLen == 0)
					c->lineStart = SDL_GetTicks();

				c->inLen += n;
			}
			else if (n == 0)
			{
				c->eof = true;
			}
			else if (errno == EAGAIN || errno == EWOULDBLOCK)
			{
				break;
			}
			else if (errno != EINTR)
			{
				closeConnection(c);
				return;
			}
		}

		char *newline = (c->inLen > 0) ? (char *)memchr(c->in, '\n', c->inLen) : NULL;
		if (newline != NULL)
		{
			const size_t length = newline - c->in;
			*newline = '\0';

			char *response = apiHandleLine(c->in, length);

			c->inLen -= length+1;
			memmove(c->in, newline+1, c->inLen);
			c->lineStart = SDL_GetTicks();

			queueOutput(c, response, false);
			if (c->fd < 0)
				return;
		}
		else if (c->inLen > API_MAX_REQUEST)
		{
			queueOutput(c, apiErrorLine("TOO_LARGE", "the request is larger than 1 MiB"), true);
			if (c->fd < 0)
				return;
		}
		else if (c->eof || (c->inLen > 0 && SDL_GetTicks()-c->lineStart > API_IO_TIMEOUT_MS))
		{
			closeConnection(c);
			return;
		}
	}

	while (c->out != NULL)
	{
		const ssize_t n = send(c->fd, &c->out[c->outPos], c->outLen - c->outPos, MSG_NOSIGNAL);
		if (n < 0)
		{
			if (errno == EINTR)
				continue;

			const bool wouldBlock = errno == EAGAIN || errno == EWOULDBLOCK;
			if (!wouldBlock || SDL_GetTicks()-c->writeStart > API_IO_TIMEOUT_MS)
				closeConnection(c);

			return;
		}

		c->outPos += n;
		if (c->outPos == c->outLen)
		{
			free(c->out);
			c->out = NULL;

			if (c->closeAfterWrite)
				closeConnection(c);
		}
	}
}

void apiSocketPoll(void)
{
	if (listenFd < 0)
		return;

	acceptConnections();

	// serve waiting requests in turn, but leave most of the frame to the tracker
	const uint32_t start = SDL_GetTicks();
	for (int32_t round = 0; round < 16 && SDL_GetTicks()-start < 4; round++)
	{
		for (int32_t i = 0; i < API_MAX_CONNECTIONS; i++)
		{
			if (connections[i].fd >= 0)
				pollConnection(&connections[i]);
		}
	}
}
