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
@property(nonatomic, readonly) NSString *version;
@property(nonatomic, readonly) NSString *bundleIdentifier;
- (BOOL)matchesQuery:(NSString *)query;
@end

// Metadata is a search hint only. A choice always launches by exact path.
NSArray<MacWSInstalledApp *> *MacWSMatchingApps(NSArray<MacWSInstalledApp *> *apps,
                                               NSString *query);
NSArray<MacWSInstalledApp *> *MacWSOtherAppCopies(NSArray<MacWSInstalledApp *> *apps,
                                                 NSString *failedPath);

// A shortcut alias may also refer to one or more installed user copies.
BOOL MacWSShortcutNeedsPicker(NSArray<MacWSInstalledApp *> *matches);
NSURL * _Nullable MacWSLocalInstallSource(MacWSInstalledApp *app);

// Only explicit Quick Launch taps use this mapping. A matched list starts
// with the pinned workspace path followed by the user's top-level copies.
NSString * _Nullable MacWSWorkspaceShortcutPath(NSString *identifier);
NSArray<MacWSInstalledApp *> *MacWSReadShortcutChoices(NSString *rootFS, NSString *identifier);

// Read the catalog once for an explicit search or a launch failure.
void MacWSLoadAppCatalog(void (^completion)(NSArray<MacWSInstalledApp *> *apps));

// Synchronous filesystem work. Call on a worker queue only when requested.
NSArray<MacWSInstalledApp *> *MacWSReadInstalledApps(NSString *rootFS);
// Open With uses the filename only as a sorting hint. It never drops an app
// or changes the guest's LaunchServices associations.
NSArray<MacWSInstalledApp *> *MacWSReadInstalledAppsForDocument(
    NSString *rootFS, NSString *documentName);

NS_ASSUME_NONNULL_END
