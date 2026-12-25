#import "MacWSSessionCheck.h"
#import "MacWSControlClient.h"
#import "macws_control_protocol.h"

NSNotificationName const MacWSSessionCheckDidChange = @"MacWSSessionCheckDidChange";

// Main queue only. Never store the raw response, which may instead contain
// an unrelated service error. A completed check can have failing items.
static NSObject *active;
static NSArray<NSString *> *outcomes;
static NSString *issue;

static NSArray<NSString *> *ParseOutcomes(NSString *message, BOOL network) {
    NSArray *keys = network ? @[@"login", @"local", @"network", @"web"] : @[@"login", @"local"];
    NSArray<NSString *> *lines = [message componentsSeparatedByString:@"\n"];
    // Older hostd versions return only the original local or network rows.
    if (lines.count == keys.count + 1) keys = [keys arrayByAddingObject:@"image"];
    if (lines.count != keys.count) return nil;
    NSMutableArray *result = [NSMutableArray array];
    for (NSUInteger i = 0; i < lines.count; ++i) {
        NSArray<NSString *> *fields = [lines[i] componentsSeparatedByString:@"="];
        if (fields.count != 2 || ![fields.firstObject isEqual:keys[i]]) return nil;
        NSString *value = fields.lastObject;
        BOOL terminated = ([keys[i] isEqual:@"local"] || [keys[i] isEqual:@"web"]) &&
            [value isEqual:@"terminated"];
        BOOL unavailable = [keys[i] isEqual:@"image"] && [value isEqual:@"unavailable"];
        if (!terminated && !unavailable && ![@[@"pass", @"fail", @"timeout"] containsObject:value]) return nil;
        [result addObject:value];
    }
    return result;
}

static void NotifyPanels(void) {
    [NSNotificationCenter.defaultCenter postNotificationName:MacWSSessionCheckDidChange object:nil];
}

static void Finish(NSObject *request, NSString *error) {
    if (active != request) return;
    active = nil;
    issue = error;
    NotifyPanels();
}

@implementation MacWSSessionCheck
+ (BOOL)isRunning { return active != nil; }

+ (BOOL)canStartInState:(MacWSControlState)state {
    return !active && state.running && MacWSCanLaunchApp(state) &&
        NSProcessInfo.processInfo.thermalState == NSProcessInfoThermalStateNominal;
}

+ (void)startWithClient:(MacWSControlClient *)client network:(BOOL)network
            stillActive:(BOOL (^)(void))stillActive {
    if (active || !stillActive()) return;
    NSObject *request = [NSObject new];
    active = request;
    outcomes = nil;
    issue = nil;
    if (NSProcessInfo.processInfo.thermalState != NSProcessInfoThermalStateNominal) {
        Finish(request, @"thermal");
        return;
    }
    NotifyPanels();
    // Hostd bounds the work. A lost XPC reply must not strand every Scene's
    // button. This single UI deadline never retries or cancels remote work.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 90 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        Finish(request, @"unavailable");
    });
    [client fetchStatus:^(NSDictionary *status) {
        if (active != request) return;
        MacWSControlState state = MacWSControlStateFromReply(status);
        if (!stillActive() || !state.connected || !state.running || !state.rootReady) {
            Finish(request, @"unavailable");
            return;
        }
        if (state.busy) {
            Finish(request, @"busy");
            return;
        }
        if (NSProcessInfo.processInfo.thermalState != NSProcessInfoThermalStateNominal) {
            Finish(request, @"thermal");
            return;
        }
        [client performOperation:@MACWS_CONTROL_OP_CHECK_SESSION
            arguments:@{@MACWS_CONTROL_KEY_CHECK_MODE: network ? @"network" : @"local",
                        @MACWS_CONTROL_KEY_CHECK_IMAGE: @YES}
            completion:^(NSDictionary *reply) {
                if (active != request) return;
                NSString *message = reply[@"message"];
                if (![message isKindOfClass:NSString.class] || message.length > 96 ||
                    [reply[@"connection_error"] boolValue]) {
                    Finish(request, @"unavailable");
                    return;
                }
                if ([reply[@"ok"] boolValue]) {
                    outcomes = ParseOutcomes(message, network);
                    Finish(request, outcomes ? nil : @"invalid");
                } else {
                    NSArray *known = @[@"unavailable", @"busy", @"thermal", @"sleeping", @"cooldown", @"invalid"];
                    Finish(request, [known containsObject:message] ? message : @"unknown");
                }
            }];
    }];
}

+ (NSString *)summaryForEnglish:(BOOL)english {
    if (active) return english ? @"Checking macOS… Allow up to 90 seconds."
                              : @"正在检查 macOS，最多需要 90 秒。";
    if (issue) {
        NSDictionary *messages = @{
            @"thermal": english ? @"Let the iPad cool down first." : @"请等待 iPad 降温后再试。",
            @"busy": english ? @"The workspace is busy." : @"工作区正忙，请稍后再试。",
            @"sleeping": english ? @"Wake the workspace first." : @"请先唤醒工作区。",
            @"cooldown": english ? @"Wait before checking again." : @"请稍候再检查。",
            @"invalid": english ? @"Unexpected check format." : @"自检请求或结果格式异常。",
            @"unavailable": english ? @"Check unavailable. Verify the workspace is running."
                                    : @"暂时无法自检，请确认工作区正在运行。",
        };
        return messages[issue] ?: (english ? @"Couldn’t complete the check." : @"未能完成自检。");
    }
    if (!outcomes) return nil;
    NSMutableArray *names = [NSMutableArray arrayWithArray:english ?
        @[@"User session", @"Local page"] : @[@"用户会话", @"本地网页"]];
    if (outcomes.count >= 4)
        [names addObjectsFromArray:english ? @[@"HTTPS", @"Web page"] : @[@"HTTPS 连接", @"在线网页"]];
    [names addObject:english ? @"Image blur" : @"图像模糊"];
    NSDictionary *labels = @{
        @"pass": english ? @"Passed" : @"通过", @"fail": english ? @"Failed" : @"未通过",
        @"timeout": english ? @"Timed out" : @"超时",
        @"unavailable": english ? @"Unavailable" : @"无法检查",
        // WebKit can report termination even if the service never started.
        @"terminated": english ? @"WebKit interrupted" : @"WebKit 加载中断",
    };
    NSMutableArray *lines = [NSMutableArray array];
    for (NSUInteger i = 0; i < outcomes.count; ++i)
        [lines addObject:[NSString stringWithFormat:@"%@ · %@", names[i], labels[outcomes[i]]]];
    // Only compare checks in the same response. A failed navigation or an
    // HTTP timeout alone says nothing about whether a content process ran.
    if ([outcomes[0] isEqual:@"pass"] && [outcomes[1] isEqual:@"terminated"]) {
        if (outcomes.count < 4) {
            [lines addObject:english
                ? @"WebKit couldn’t load a local page. Choose Include Network Check to test HTTPS separately."
                : @"WebKit 未能加载本地网页。可选择“包含联网检查”单独验证 HTTPS 连接。"];
        } else if ([outcomes[2] isEqual:@"pass"] && [outcomes[3] isEqual:@"terminated"]) {
            [lines addObject:english
                ? @"HTTPS retrieved the page, but WebKit couldn’t display either test page. Safari may show a blank page."
                : @"HTTPS 已获取网页正文，但 WebKit 未能显示本地和在线测试页。Safari 可能显示空白页。"];
        }
    }
    return [lines componentsJoinedByString:@"\n"];
}
@end
