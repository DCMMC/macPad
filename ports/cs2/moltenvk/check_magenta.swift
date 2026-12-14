// Offline sRGB screen for the historical saturated magenta artifact.
// Report candidates for visual review. Color alone cannot classify artwork.
import CoreGraphics
import Foundation
import ImageIO

func inspect(_ path: String) -> Bool {
    let url = URL(fileURLWithPath: path)
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
          let space = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(data: nil, width: image.width, height: image.height,
                                  bitsPerComponent: 8, bytesPerRow: image.width * 4,
                                  space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
          let data = context.data else { return false }
    let w = image.width, h = image.height
    context.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    let pixels = data.assumingMemoryBound(to: UInt8.self)
    var peak = 0, candidates = 0, saturated = 0, longest = 0
    for y in 0..<h {
        var run = 0
        for x in 0..<w {
            let i = 4 * (y * w + x)
            let excess = min(Int(pixels[i]), Int(pixels[i + 2])) - Int(pixels[i + 1])
            peak = max(peak, excess)
            if excess >= 160 { saturated += 1 }
            if excess >= 80 {
                candidates += 1
                run += 1
                longest = max(longest, run)
            } else {
                run = 0
            }
        }
    }
    print(url.lastPathComponent, w, h, peak, candidates, saturated, longest, separator: "\t")
    return true
}

guard CommandLine.arguments.count > 1 else { exit(2) }
print("file\twidth\theight\tpeak\tpixels_ge80\tpixels_ge160\tmax_horizontal_run_ge80")
for path in CommandLine.arguments.dropFirst() {
    if !autoreleasepool(invoking: { inspect(path) }) {
        FileHandle.standardError.write(Data("Cannot decode \(path)\n".utf8))
        exit(1)
    }
}
