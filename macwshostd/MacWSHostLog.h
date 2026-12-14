#pragma once

#import <Foundation/Foundation.h>

// All hostd modules use the daemon's single serial timestamped log.
void HostLog(NSString *format, ...) NS_FORMAT_FUNCTION(1, 2);
