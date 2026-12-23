// PDF をページごとに画像と文字へ書き出し、指定した色に近いピクセルを数える。
// 使い方: swift pdf_probe.swift <色 rrggbb> <出力先> <PDF> <接頭辞> [<PDF> <接頭辞> ...]
// 標準出力: {"<接頭辞>": [{"page": 1, "highlight": 1234}, ...], ...}
import AppKit
import PDFKit

func die(_ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(1)
}

let args = CommandLine.arguments
guard args.count >= 5, (args.count - 3) % 2 == 0, let rgb = UInt32(args[1], radix: 16) else {
    die("usage: swift pdf_probe.swift <rrggbb> <outdir> <pdf> <prefix> [<pdf> <prefix> ...]")
}
let target = [Int((rgb >> 16) & 0xff), Int((rgb >> 8) & 0xff), Int(rgb & 0xff)]
let outDir = args[2]
let scale: CGFloat = 1.5
// 文字の縁はアンチエイリアスで色が混ざるので、少し幅を持たせて数える
let tolerance = 24

var result: [String: [[String: Int]]] = [:]
var index = 3
while index < args.count {
    let path = args[index]
    let prefix = args[index + 1]
    index += 2
    guard let doc = PDFDocument(url: URL(fileURLWithPath: path)) else {
        die("PDF を開けない: \(path)")
    }
    var pages: [[String: Int]] = []
    for n in 0..<doc.pageCount {
        guard let page = doc.page(at: n) else { die("ページを読めない: \(path) p\(n + 1)") }
        let box = page.bounds(for: .mediaBox)
        let width = Int(box.width * scale)
        let height = Int(box.height * scale)
        // 色空間を sRGB に固定しないと、画面の設定によって数える色がずれる
        guard let ctx = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!,
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ), let data = ctx.data else { die("画像を作れない: \(path) p\(n + 1)") }
        ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        ctx.scaleBy(x: scale, y: scale)
        page.draw(with: .mediaBox, to: ctx)

        let pixels = data.bindMemory(to: UInt8.self, capacity: width * height * 4)
        var highlight = 0
        for p in 0..<(width * height) {
            let o = p * 4
            if abs(Int(pixels[o]) - target[0]) <= tolerance
                && abs(Int(pixels[o + 1]) - target[1]) <= tolerance
                && abs(Int(pixels[o + 2]) - target[2]) <= tolerance {
                highlight += 1
            }
        }

        guard let image = ctx.makeImage(),
              let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
        else { die("PNG にできない: \(path) p\(n + 1)") }
        do {
            try png.write(to: URL(fileURLWithPath: "\(outDir)/\(prefix)-p\(n + 1).png"))
            try (page.string ?? "").write(
                toFile: "\(outDir)/\(prefix)-p\(n + 1).txt", atomically: true, encoding: .utf8)
        } catch {
            die("書き出せない: \(error)")
        }
        pages.append(["page": n + 1, "highlight": highlight])
    }
    result[prefix] = pages
}

let json = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
print(String(data: json, encoding: .utf8)!)
