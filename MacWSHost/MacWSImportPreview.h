#pragma once
#import "MacWSImportPath.h"
#import <CoreGraphics/CoreGraphics.h>
#import <ImageIO/ImageIO.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <sys/stat.h>
#include <unistd.h>

// Only for explicit, local previews. Neither import nor Open With has these limits.
typedef NS_ENUM(NSUInteger, MacWSPreviewKind) {
    MacWSPreviewNone, MacWSPreviewText, MacWSPreviewImage, MacWSPreviewPDF
};

static inline MacWSPreviewKind MacWSPreviewKindForPath(NSString *path) {
    if (!path.pathExtension.length) return MacWSPreviewNone;
    UTType *type = [UTType typeWithFilenameExtension:path.pathExtension];
    if ([type conformsToType:UTTypePDF]) return MacWSPreviewPDF;
    if ([type conformsToType:UTTypeImage]) return MacWSPreviewImage;
    if (([type conformsToType:UTTypeText] && ![type conformsToType:UTTypeRTF]) ||
        [@[@"md", @"log"] containsObject:path.pathExtension.lowercaseString])
        return MacWSPreviewText;
    return MacWSPreviewNone;
}

// The guest can change the tree. Pin each directory, including Users and
// Shared, and never ask a decoder to reopen the name or map a mutable file.
static inline NSData *MacWSPreviewSnapshot(NSString *root, NSString *guest,
                                           BOOL *tooLarge) {
    *tooLarge = NO;
    if (!MacWSIsImportedDocument(guest)) return nil;
    MacWSPreviewKind kind = MacWSPreviewKindForPath(guest);
    if (!kind) return nil;
    const int flags = O_RDONLY | O_NOFOLLOW | O_CLOEXEC;
    int fd = open(root.fileSystemRepresentation, flags | O_DIRECTORY);
    if (fd < 0) return nil;
    NSArray<NSString *> *parts = [[guest substringFromIndex:1] componentsSeparatedByString:@"/"];
    for (NSUInteger i = 0; i < parts.count; ++i) {
        int mode = i + 1 == parts.count ? O_NONBLOCK : O_DIRECTORY;
        int next = openat(fd, parts[i].fileSystemRepresentation, flags | mode);
        close(fd);
        if (next < 0) return nil;
        fd = next;
    }
    @try {
        struct stat before, after;
        if (fstat(fd, &before) || !S_ISREG(before.st_mode) ||
            before.st_uid != geteuid() || before.st_nlink != 1 || before.st_size < 0)
            return nil;
        if (before.st_size > (kind == MacWSPreviewText ? 256 * 1024 : 16 * 1024 * 1024)) {
            *tooLarge = YES;
            return nil;
        }
        NSMutableData *snapshot = [NSMutableData dataWithLength:(NSUInteger)before.st_size];
        for (NSUInteger offset = 0; offset < snapshot.length;) {
            ssize_t count = read(fd, (uint8_t *)snapshot.mutableBytes + offset,
                                 snapshot.length - offset);
            if (count < 0 && errno == EINTR) continue;
            if (count <= 0) return nil;
            offset += (NSUInteger)count;
        }
        if (fstat(fd, &after) || before.st_size != after.st_size ||
            before.st_mtimespec.tv_sec != after.st_mtimespec.tv_sec ||
            before.st_mtimespec.tv_nsec != after.st_mtimespec.tv_nsec ||
            before.st_ctimespec.tv_sec != after.st_ctimespec.tv_sec ||
            before.st_ctimespec.tv_nsec != after.st_ctimespec.tv_nsec)
            return nil;
        return snapshot;
    } @finally {
        close(fd);
    }
}

static inline NSString *MacWSPreviewPlainText(NSData *data) {
    const uint8_t *bytes = data.bytes;
    BOOL utf16 = data.length >= 2 && ((bytes[0] == 0xff && bytes[1] == 0xfe) ||
                                     (bytes[0] == 0xfe && bytes[1] == 0xff));
    NSString *text = [[NSString alloc] initWithData:data
        encoding:utf16 ? NSUTF16StringEncoding : NSUTF8StringEncoding];
    if (!text.length) return nil;
    NSMutableCharacterSet *binary = [NSMutableCharacterSet characterSetWithRange:NSMakeRange(0, 32)];
    [binary removeCharactersInString:@"\n\r\t"];
    return [text rangeOfCharacterFromSet:binary].location == NSNotFound ? text : nil;
}

// Quartz applies the page's /Rotate and crop origin. A tightly fitted bitmap
// clips marks outside the crop box, including when the page is sideways.
static inline CGImageRef MacWSCreatePDFPreview(CGPDFDocumentRef document, size_t edge) {
    if (!document || !CGPDFDocumentIsUnlocked(document) || !edge || edge > 2048) return NULL;
    CGPDFPageRef page = CGPDFDocumentGetPage(document, 1);
    if (!page) return NULL;
    CGRect media = CGPDFPageGetBoxRect(page, kCGPDFMediaBox);
    CGRect crop = CGRectIntersection(media, CGPDFPageGetBoxRect(page, kCGPDFCropBox));
    CGPDFBox box = CGRectIsEmpty(crop) ? kCGPDFMediaBox : kCGPDFCropBox;
    CGRect visible = box == kCGPDFMediaBox ? media : crop;
    CGSize size = visible.size;
    if (!(size.width > 0 && size.height > 0) ||
        !isfinite(visible.origin.x) || !isfinite(visible.origin.y) ||
        !isfinite(size.width) || !isfinite(size.height)) return NULL;
    if (CGPDFPageGetRotationAngle(page) % 180 != 0)
        size = CGSizeMake(size.height, size.width);
    CGFloat longest = MAX(size.width, size.height);
    size_t width = MAX(1, round(edge * (size.width / longest)));
    size_t height = MAX(1, round(edge * (size.height / longest)));
    if (!isfinite(width / size.width) || !isfinite(height / size.height)) return NULL;
    CGColorSpaceRef rgb = CGColorSpaceCreateDeviceRGB();
    CGContextRef bitmap = CGBitmapContextCreate(NULL, width, height, 8, 0, rgb,
        kCGImageAlphaNoneSkipLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(rgb);
    if (!bitmap) return NULL;
    CGRect bounds = CGRectMake(0, 0, width, height);
    CGContextSetRGBFillColor(bitmap, 1, 1, 1, 1);
    CGContextFillRect(bitmap, bounds);
    // Quartz can leave small pages centered at 1:1. Have it rotate and
    // translate in page units, then map the cropped extent to the bitmap.
    CGContextScaleCTM(bitmap, width / size.width, height / size.height);
    CGContextConcatCTM(bitmap, CGPDFPageGetDrawingTransform(page, box,
        (CGRect){CGPointZero, size}, 0, true));
    CGContextDrawPDFPage(bitmap, page);
    CGImageRef image = CGBitmapContextCreateImage(bitmap);
    CGContextRelease(bitmap);
    return image;
}

static inline CGImageRef MacWSCreateImageThumbnail(CGImageSourceRef source, size_t edge) {
    NSDictionary *options = @{
        (__bridge NSString *)kCGImageSourceCreateThumbnailFromImageAlways: @YES,
        (__bridge NSString *)kCGImageSourceCreateThumbnailWithTransform: @YES,
        (__bridge NSString *)kCGImageSourceThumbnailMaxPixelSize: @(edge),
        (__bridge NSString *)kCGImageSourceShouldCacheImmediately: @YES
    };
    return CGImageSourceCreateThumbnailAtIndex(source, 0, (__bridge CFDictionaryRef)options);
}

static inline CGImageRef MacWSCreateImportPreview(NSData *data, MacWSPreviewKind kind) {
    if (!data.length) return NULL;
    if (kind == MacWSPreviewPDF) {
        CGDataProviderRef provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
        if (!provider) return NULL;
        CGPDFDocumentRef document = CGPDFDocumentCreateWithProvider(provider);
        CGDataProviderRelease(provider);
        CGImageRef page = MacWSCreatePDFPreview(document, 2048);
        if (document) CGPDFDocumentRelease(document);
        return page;
    }
    if (kind != MacWSPreviewImage) return NULL;
    CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)data, NULL);
    if (!source) return NULL;
    NSDictionary *info = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source, 0, NULL));
    uint64_t w = [info[(__bridge NSString *)kCGImagePropertyPixelWidth] unsignedLongLongValue];
    uint64_t h = [info[(__bridge NSString *)kCGImagePropertyPixelHeight] unsignedLongLongValue];
    CGImageRef image = w && h && w <= 64000000 / h
        ? MacWSCreateImageThumbnail(source, 2048) : NULL;
    CFRelease(source);
    return image;
}
