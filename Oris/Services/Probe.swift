#if DEBUG
import Foundation
import Speech
@preconcurrency import Translation

/// Debug only: prints what on-device speech and translation this device has.
enum Probe {
    nonisolated static func run() async {
        print("PROBE transcriber.isAvailable=\(SpeechTranscriber.isAvailable)")
        let supported = await SpeechTranscriber.supportedLocales
        print("PROBE transcriber.supported(\(supported.count))=\(supported.map { $0.identifier(.bcp47) }.sorted().joined(separator: ","))")
        let installed = await SpeechTranscriber.installedLocales
        print("PROBE transcriber.installed=\(installed.map { $0.identifier(.bcp47) }.sorted().joined(separator: ","))")
        let dictation = await DictationTranscriber.supportedLocales
        print("PROBE dictation.supported(\(dictation.count))=\(dictation.map { $0.identifier(.bcp47) }.sorted().joined(separator: ","))")
        let availability = LanguageAvailability()
        let languages = await availability.supportedLanguages
        print("PROBE translation.supported(\(languages.count))=\(languages.map { $0.minimalIdentifier }.sorted().joined(separator: ","))")
        for (a, b) in [("en", "es"), ("es", "en"), ("en", "ja"), ("ar", "ur"), ("en", "zh")] {
            let status = await availability.status(from: Locale.Language(identifier: a), to: Locale.Language(identifier: b))
            print("PROBE translation \(a)->\(b)=\(status)")
        }
        print("PROBE done")
    }
}
#endif
