#pragma once
#import <Foundation/Foundation.h>

// All paths use the macOS workspace namespace, even when proc_pidpath
// returned the iPadOS mount prefix. A failed lookup conveys no authority.
NSString *RootExecutablePathForPID(pid_t pid);
pid_t FindRunningRootExecutable(NSString *rootPath);
pid_t WaitForRunningRootExecutable(NSString *rootPath, NSTimeInterval timeout);
