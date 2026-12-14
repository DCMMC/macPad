#pragma once

#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

// Only built-in shortcuts have an identifier, availability bit or URL action.
// A downloaded bundle can never acquire a shortcut by claiming its display name.
@interface MacWSAppShortcut : NSObject
@property(nonatomic, readonly) NSString *identifier;
@property(nonatomic, readonly) NSString *availabilityKey;
@property(nonatomic, readonly) NSString *symbol;
@property(nonatomic, readonly) BOOL hiddenWhenUnavailable;
@property(nonatomic, readonly) BOOL requiresConfirmation;
- (NSString *)titleForEnglish:(BOOL)english;
@end

NSArray<MacWSAppShortcut *> *MacWSAppShortcuts(void);
MacWSAppShortcut * _Nullable MacWSShortcutForQuery(NSString *query);
BOOL MacWSIsAppShortcutURL(NSString *action);

// Discovery is read-only. The guest path remains authoritative for selection,
// including identically named apps from different installation directories.
@interface MacWSInstalledApp : NSObject
@property(nonatomic, readonly) NSString *guestPath;
@property(nonatomic, readonly) NSString *name;
- (BOOL)matchesQuery:(NSString *)query;
@end

// Synchronous filesystem work. Call on a worker queue only when requested.
NSArray<MacWSInstalledApp *> *MacWSReadInstalledApps(NSString *rootFS);
// Open With uses the filename only as a sorting hint. It never drops an app
// or changes the guest's LaunchServices associations.
NSArray<MacWSInstalledApp *> *MacWSReadInstalledAppsForDocument(
    NSString *rootFS, NSString *documentName);

NS_ASSUME_NONNULL_END
