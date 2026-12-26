// On-device analysis with Apple's Vision framework.
// Usage: vision input.tsv output.jsonl languages
//   input.tsv: uuid <TAB> image path <TAB> 1 to read text, else 0
// Appends one JSON object per image, so an interrupted run can be resumed.
import CoreGraphics
import Foundation
import ImageIO
import Vision

let args = CommandLine.arguments
let rows = try String(contentsOfFile: args[1], encoding: .utf8)
  .split(separator: "\n").map { $0.split(separator: "\t").map(String.init) }
let languages = args[3].split(separator: ",").map(String.init)
if !FileManager.default.fileExists(atPath: args[2]) {
  FileManager.default.createFile(atPath: args[2], contents: nil)
}
let output = FileHandle(forWritingAtPath: args[2])!
output.seekToEndOfFile()
output.write(Data("\n".utf8))  // ends a line that an interrupted run may have cut short
let lock = NSLock()
nonisolated(unsafe) var done = 0

/// Mean brightness, contrast and sharpness (variance of the Laplacian).
func stats(_ image: CGImage) -> (mean: Double, contrast: Double, sharpness: Double) {
  let w = 256, h = max(16, min(512, 256 * image.height / max(1, image.width)))
  var px = [UInt8](repeating: 0, count: w * h)
  px.withUnsafeMutableBytes { buffer in
    let context = CGContext(
      data: buffer.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w,
      space: CGColorSpaceCreateDeviceGray(), bitmapInfo: 0)!
    context.interpolationQuality = .medium
    context.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
  }
  var s = 0.0, s2 = 0.0, l = 0.0, l2 = 0.0, n = 0.0
  for y in 1..<(h - 1) {
    for x in 1..<(w - 1) {
      let i = y * w + x, v = Double(px[i])
      let k = 4 * v - Double(px[i - 1]) - Double(px[i + 1]) - Double(px[i - w]) - Double(px[i + w])
      s += v; s2 += v * v; l += k; l2 += k * k; n += 1
    }
  }
  return (s / n, max(0, s2 / n - (s / n) * (s / n)).squareRoot(), l2 / n - (l / n) * (l / n))
}

func analyze(_ row: [String]) -> [String: Any] {
  var out: [String: Any] = ["uuid": row[0]]
  let options: [CFString: Any] = [
    kCGImageSourceCreateThumbnailFromImageAlways: true,
    kCGImageSourceThumbnailMaxPixelSize: 720,
    kCGImageSourceCreateThumbnailWithTransform: true,
  ]
  guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: row[1]) as CFURL, nil),
    let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
  else {
    out["error"] = "cannot load image"
    return out
  }
  let classify = VNClassifyImageRequest()
  let print = VNGenerateImageFeaturePrintRequest()
  let aesthetics = VNCalculateImageAestheticsScoresRequest()
  let faces = VNDetectFaceCaptureQualityRequest()
  let text = VNRecognizeTextRequest()
  text.recognitionLevel = .accurate
  text.recognitionLanguages = languages
  var requests: [VNRequest] = [classify, print, aesthetics, faces]
  if row[2] == "1" { requests.append(text) }
  do { try VNImageRequestHandler(cgImage: image).perform(requests) } catch { out["error"] = "\(error)" }

  var labels: [String: Double] = [:]
  for r in classify.results ?? [] where r.confidence > 0.15 { labels[r.identifier] = Double(r.confidence) }
  out["labels"] = labels
  out["aesthetics"] = Double(aesthetics.results?.first?.overallScore ?? 0)
  out["faces"] = (faces.results ?? []).filter { $0.boundingBox.width * $0.boundingBox.height > 0.005 }
    .map { Double($0.faceCaptureQuality ?? 0) }
  if row[2] == "1" {
    out["text"] = (text.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: " ")
  }
  let s = stats(image)
  out["brightness"] = s.mean
  out["contrast"] = s.contrast
  out["sharpness"] = s.sharpness
  if let feature = print.results?.first { out["vector"] = feature.data.base64EncodedString() }
  return out
}

DispatchQueue.concurrentPerform(iterations: rows.count) { i in
  autoreleasepool {
    var line = try! JSONSerialization.data(withJSONObject: analyze(rows[i]))
    line.append(0x0A)
    lock.lock()
    output.write(line)
    done += 1
    if done % 500 == 0 { FileHandle.standardError.write(Data("  \(done)/\(rows.count)\n".utf8)) }
    lock.unlock()
  }
}
