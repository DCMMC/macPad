#pragma once

// An explicit, unprivileged preflight for Steam's first play option.
// Return 0 only for Play, 2 for Cancel and a nonzero error otherwise.
int MacWSHOI4Launcher(void);
