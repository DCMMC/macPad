#pragma once
#import <TargetConditionals.h>
#if TARGET_OS_OSX
#import <AppKit/AppKit.h>
#else
#import <UIKit/UIKit.h>
#endif
#include <ctype.h>

// Admit only text and basic formatting before calling the system RTF reader.
// In particular, fields, objects, pictures, files, binary and HTML destinations
// must not reach the reader. Never autodetect the document type.
static BOOL MacWSLicenseTextRTF(NSData *data) {
    const unsigned char *bytes = data.bytes;
    NSUInteger length = data.length, depth = 0;
    if (length < 8 || memcmp(bytes, "{\\rtf1", 6) ||
        (!isspace(bytes[6]) && bytes[6] != '\\' && bytes[6] != '{')) return NO;
    NSString *words =
        @"rtf ansi ansicpg mac deff deflang uc u fonttbl f fcharset cpg fnil froman fswiss "
        "fmodern fscript fdecor ftech fbidi colortbl red green blue cf cb highlight "
        "cocoartf cocoasubrtf cocoaplatform cocoatextscaling expandedcolortbl cssrgb csgenericrgb c "
        "vieww viewh viewkind margl margr deftab pardeftab pardirnatural partightenfactor "
        "par pard plain line tab tx ql qr qc qj fi li ri sb sa sl slmult b i fs ul ulc ulnone "
        "strike expnd expndtw kerning lang emdash endash bullet lquote rquote ldblquote rdblquote";
    NSSet *allowed = [NSSet setWithArray:[words componentsSeparatedByString:@" "]];
    for (NSUInteger i = 0; i < length;) {
        unsigned char c = bytes[i++];
        if (!c || (i > 1 && !depth && !isspace(c))) return NO;
        if (c == '{' && ++depth > 64) return NO;
        if (c == '}') depth--;
        if (c != '\\') continue;
        if (i == length) return NO;
        c = bytes[i++];
        if (c == '\'') {
            if (i + 2 > length || !isxdigit(bytes[i]) || !isxdigit(bytes[i + 1])) return NO;
            i += 2;
        } else if (isalpha(c)) {
            NSUInteger start = i - 1;
            while (i < length && isalpha(bytes[i])) i++;
            if (i - start > 32) return NO;
            NSString *word = [[NSString alloc] initWithBytes:bytes + start
                length:i - start encoding:NSASCIIStringEncoding];
            if (![allowed containsObject:word]) return NO;
        } else if (!c || !strchr("\\{}*~-_\r\n", c)) {
            return NO;
        }
    }
    return depth == 0;
}

static NSString *MacWSLicensePlainText(NSDictionary *review) {
    if (![review isKindOfClass:NSDictionary.class]) return nil;
    NSString *token = review[@"token"], *package = review[@"package"], *language = review[@"language"];
    NSString *format = review[@"format"], *encoded = review[@"data"];
    NSCharacterSet *space = NSCharacterSet.whitespaceAndNewlineCharacterSet;
    NSCharacterSet *hex = [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"];
    const NSUInteger limit = 256 * 1024;
    if (![token isKindOfClass:NSString.class] || token.length != 64 ||
        [token rangeOfCharacterFromSet:hex.invertedSet].location != NSNotFound ||
        ![format isKindOfClass:NSString.class] ||
        (![format isEqual:@"rtf"] && ![format isEqual:@"txt"]) ||
        ![encoded isKindOfClass:NSString.class] || !encoded.length ||
        encoded.length % 4 || encoded.length > ((limit + 2) / 3) * 4) return nil;
    NSUInteger padding = [encoded hasSuffix:@"=="] ? 2 : [encoded hasSuffix:@"="] ? 1 : 0;
    if (encoded.length / 4 * 3 - padding > limit) return nil;
    for (id name in @[package ?: @"", language ?: @""]) {
        if (![name isKindOfClass:NSString.class] || [name length] > 255 ||
            ![name stringByTrimmingCharactersInSet:space].length ||
            [name isEqual:@"."] || [name isEqual:@".."] ||
            [name containsString:@"/"] || [name containsString:@"\\"] ||
            [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound ||
            [name rangeOfCharacterFromSet:NSCharacterSet.newlineCharacterSet].location != NSNotFound)
            return nil;
    }
    NSData *data = [[NSData alloc] initWithBase64EncodedString:encoded options:0];
    if (!data.length || data.length > limit || ![[data base64EncodedStringWithOptions:0] isEqual:encoded])
        return nil;
    NSString *text;
    if ([format isEqual:@"rtf"]) {
        if (!MacWSLicenseTextRTF(data)) return nil;
        NSAttributedString *document;
        @try {
            document = [[NSAttributedString alloc] initWithData:data
                options:@{NSDocumentTypeDocumentOption:NSRTFTextDocumentType}
                documentAttributes:nil error:nil];
        } @catch (__unused NSException *exception) {
            return nil;
        }
        __block BOOL interactive = NO;
        [document enumerateAttributesInRange:NSMakeRange(0, document.length) options:0
            usingBlock:^(NSDictionary *attrs, __unused NSRange range, BOOL *stop) {
                if (attrs[NSLinkAttributeName] || attrs[NSAttachmentAttributeName])
                    interactive = *stop = YES;
            }];
        if (interactive) return nil;
        text = document.string;
    } else {
        text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    }
    if (!text.length || text.length > limit ||
        [text rangeOfString:@"[^\\p{Z}\\p{C}]" options:NSRegularExpressionSearch].location == NSNotFound ||
        [text rangeOfCharacterFromSet:[NSCharacterSet characterSetWithCharactersInString:
            @"\0\uFFFC\uFFFD"]].location != NSNotFound ||
        [text rangeOfString:@"<\\s*[/!?]?[A-Za-z][^<>]*>" options:NSRegularExpressionSearch].location
            != NSNotFound) return nil;
    return text;
}
