#pragma once

// Exit status shared by a fresh Ventura check and its iOS supervisor.
// The timeout utility itself reports 124. Reserve other launcher failures.
enum {
    MacWSCheckTimedOut = 124,
    MacWSCheckContentTerminated = 42,
};
