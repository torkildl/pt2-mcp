#pragma once

/* Local JSON API for the MCP server (docs/API.md). These are the only functions that
** upstream files call. All of them must be called from the main thread.
*/

#include <stdint.h>
#include <stdbool.h>

void apiStart(void); // does nothing unless PT2_MCP=1 is set in the environment
void apiPoll(void); // called once per video frame
void apiPollInDialog(void); // the same, from inside askBox()
void apiEndRender(void); // stops MOD2WAV and completes its clean-up. Must be called before a quit dialog opens
void apiStop(void);

// true if askBox() was reached from inside an API call: it must then return *returnValue instead of blocking
bool apiAnswersDialog(uint32_t dialogType, uint32_t *returnValue);
