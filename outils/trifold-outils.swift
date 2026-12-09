// trifold-outils — aides natives de Trifold, frameworks d'Apple seulement.
//   trifold-outils ocr <image>                 texte reconnu par Vision (fr-FR), JSON {texte, confiance}
//   trifold-outils agenda <debut> <fin>         événements du Calendrier (dates ISO 8601), JSON
//   trifold-outils calendriers                  calendriers modifiables, JSON {defaut, calendriers}
//   trifold-outils evenement <titre> <AAAA-MM-JJ> <HH:MM|-> <minutes> <calendrier|-> <lieu|-> <notes>
//                                               crée un événement, JSON {id, calendrier}
//   trifold-outils retire <id>                  retire un événement d'essai (titre « Trifold-essai… » seulement)
//   trifold-outils disponible                   état d'Apple Intelligence, JSON {disponible, raison}
//   trifold-outils structurer                   stdin {texte, aujourdhui, consignes, lexique} → fragments, tâches, rdv
//   trifold-outils arbitrer                     stdin {themes, fragments} → {choix:[{id, dossier, theme, certitude}]}
//   trifold-outils rediger                      stdin {consignes, objet, date, participants, texte} → {texte}
//   trifold-outils geocode <adresse>            CLGeocoder, JSON {adresse, lat, lon}
//   trifold-outils ici                          position actuelle (CoreLocation, 15 s), JSON {adresse, lat, lon}
// Build : outils/build.sh

import Foundation
import Vision
import AppKit
import EventKit
import CoreLocation
import FoundationModels

func sortir(_ objet: Any) {
    let data = try! JSONSerialization.data(withJSONObject: objet, options: [])
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write("\n".data(using: .utf8)!)
}

func erreur(_ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(1)
}

func entree() -> [String: Any] {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    guard let objet = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
        erreur("entrée JSON attendue sur stdin")
    }
    return objet
}

// MARK: - Vision

func ocr(_ chemin: String) {
    guard let image = NSImage(contentsOfFile: chemin),
          let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil)
    else { erreur("image illisible : \(chemin)") }
    let requete = VNRecognizeTextRequest()
    requete.recognitionLanguages = ["fr-FR", "en-US"]
    requete.recognitionLevel = .accurate
    requete.usesLanguageCorrection = true
    do { try VNImageRequestHandler(cgImage: cg, options: [:]).perform([requete]) }
    catch { erreur("vision : \(error.localizedDescription)") }
    var lignes: [String] = []
    var total: Float = 0
    var minimum: Float = 1
    for obs in requete.results ?? [] {
        if let c = obs.topCandidates(1).first {
            lignes.append(c.string)
            total += c.confidence
            minimum = min(minimum, c.confidence)
        }
    }
    let conf = lignes.isEmpty ? 0 : total / Float(lignes.count)
    sortir(["texte": lignes.joined(separator: "\n"), "confiance": conf, "minimum": lignes.isEmpty ? 0 : minimum])
}

// MARK: - EventKit

func acces() -> EKEventStore {
    let store = EKEventStore()
    let sem = DispatchSemaphore(value: 0)
    var accorde = false
    store.requestFullAccessToEvents { ok, _ in accorde = ok; sem.signal() }
    _ = sem.wait(timeout: .now() + 20)
    guard accorde else { erreur("accès au Calendrier refusé") }
    return store
}

func agenda(_ debut: String, _ fin: String) {
    let iso = ISO8601DateFormatter()
    iso.formatOptions = [.withInternetDateTime]
    guard let d = iso.date(from: debut), let f = iso.date(from: fin) else { erreur("dates ISO attendues") }
    let store = acces()
    let pred = store.predicateForEvents(withStart: d, end: f, calendars: nil)
    var liste: [[String: Any]] = []
    for e in store.events(matching: pred) {
        liste.append([
            "titre": e.title ?? "",
            "debut": iso.string(from: e.startDate),
            "fin": iso.string(from: e.endDate),
            "lieu": e.location ?? "",
            "notes": String((e.notes ?? "").prefix(300)),
            "journee": e.isAllDay,
            "calendrier": e.calendar.title,
        ])
    }
    sortir(liste)
}

func calendriers() {
    let store = acces()
    let noms = store.calendars(for: .event).filter { $0.allowsContentModifications }.map { $0.title }.sorted()
    sortir(["defaut": store.defaultCalendarForNewEvents?.title ?? "", "calendriers": noms])
}

func evenement(_ a: [String]) {
    let store = acces()
    let (titre, jour, heure, lieu, notes) = (a[0], a[1], a[2], a[5], a[6])
    let minutes = Double(a[3]) ?? 60
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.timeZone = TimeZone.current
    let e = EKEvent(eventStore: store)
    if heure == "-" {
        f.dateFormat = "yyyy-MM-dd"
        guard let d = f.date(from: jour) else { erreur("date attendue en AAAA-MM-JJ") }
        e.isAllDay = true
        e.startDate = d
        e.endDate = d
    } else {
        f.dateFormat = "yyyy-MM-dd HH:mm"
        guard let d = f.date(from: "\(jour) \(heure)") else { erreur("date ou heure illisible") }
        e.startDate = d
        e.endDate = d.addingTimeInterval(minutes * 60)
    }
    let cal = store.calendars(for: .event).first { $0.title == a[4] && $0.allowsContentModifications }
        ?? store.defaultCalendarForNewEvents
    guard let calendrier = cal else { erreur("aucun calendrier modifiable") }
    e.calendar = calendrier
    e.title = titre
    if lieu != "-" { e.location = lieu }
    if !notes.isEmpty { e.notes = notes }
    do { try store.save(e, span: .thisEvent, commit: true) }
    catch { erreur("calendrier : \(error.localizedDescription)") }
    sortir(["id": e.eventIdentifier ?? "", "calendrier": calendrier.title])
}

func retire(_ ident: String) {
    let store = acces()
    guard let e = store.event(withIdentifier: ident) else { erreur("événement introuvable") }
    guard (e.title ?? "").hasPrefix("Trifold-essai") else { erreur("refus : ce n'est pas un événement d'essai") }
    do { try store.remove(e, span: .thisEvent, commit: true) }
    catch { erreur("calendrier : \(error.localizedDescription)") }
    sortir(["retire": ident])
}

// MARK: - Apple Intelligence (Foundation Models)

func raisonIndisponible() -> String? {
    switch SystemLanguageModel.default.availability {
    case .available:
        return nil
    case .unavailable(.deviceNotEligible):
        return "ce Mac ne prend pas en charge Apple Intelligence"
    case .unavailable(.appleIntelligenceNotEnabled):
        return "Apple Intelligence est désactivée dans Réglages Système"
    case .unavailable(.modelNotReady):
        return "le modèle d'Apple Intelligence se télécharge encore"
    case .unavailable(_):
        return "Apple Intelligence indisponible"
    }
}

func disponible() {
    let raison = raisonIndisponible()
    sortir(["disponible": raison == nil, "raison": raison ?? ""])
}

func exigerModele() {
    if let raison = raisonIndisponible() { erreur(raison) }
}

@Generable
struct TacheLue {
    @Guide(description: "Action complète avec son complément, commence par un verbe à l'infinitif (« Appeler le notaire »)")
    var action: String
    @Guide(description: "Échéance AAAA-MM-JJ, vide si la note n'en donne pas")
    var echeance: String
}

@Generable
struct RdvLu {
    @Guide(description: "Objet court du rendez-vous, avec la personne rencontrée")
    var objet: String
    @Guide(description: "Date AAAA-MM-JJ")
    var date: String
    @Guide(description: "Heure HH:MM, vide si la note n'en donne pas")
    var heure: String
    @Guide(description: "Durée en minutes, 0 si la note n'en donne pas")
    var duree_min: Int
    @Guide(description: "Lieu, vide si la note n'en donne pas")
    var lieu: String
}

@Generable
struct FragmentLu {
    @Guide(description: "tache, rdv ou information")
    var nature: String
    @Guide(description: "Transcription du fragment, telle quelle")
    var texte: String
    @Guide(description: "Date écrite en tête du fragment AAAA-MM-JJ ; vide si aucune date n'est écrite, jamais la date du jour")
    var date_ecrite: String
    @Guide(description: "Sujet en 3 à 8 mots")
    var sujet: String
    var personnes: [String]
    @Guide(description: "Actions à faire écrites dans ce fragment")
    var taches: [TacheLue]
    @Guide(description: "Rendez-vous à venir écrits dans ce fragment (« RDV mardi 10h avec Durand »)")
    var rdv: [RdvLu]
}

@Generable
struct ReunionLue {
    var objet: String
    var participants: [String]
}

@Generable
struct PageLue {
    @Guide(description: "Un fragment par sujet. Une ligne « RDV … » ou « rendez-vous … » forme son propre fragment, de nature rdv, avec son rendez-vous dans rdv")
    var fragments: [FragmentLu]
    @Guide(description: "Absent, sauf si la page porte une liste de présents, un ordre du jour ou des décisions de réunion")
    var reunion: ReunionLue?
}

@Generable
struct ChoixLu {
    var id: Int
    @Guide(description: "Code du dossier choisi parmi les candidats, ou « aucun »")
    var dossier: String
    @Guide(description: "Clé du thème choisi")
    var theme: String
    @Guide(description: "Certitude entre 0 et 1")
    var certitude: Double
}

@Generable
struct Arbitrage {
    var choix: [ChoixLu]
}

func vide(_ s: String) -> Any { s.trimmingCharacters(in: .whitespaces).isEmpty ? NSNull() : s }

func semaine(_ jour: String) -> String {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.dateFormat = "yyyy-MM-dd"
    guard let d = f.date(from: jour) else { return jour }
    let nom = DateFormatter()
    nom.locale = Locale(identifier: "fr_FR")
    nom.dateFormat = "EEEE"
    let jours = (1...7).compactMap { Calendar.current.date(byAdding: .day, value: $0, to: d) }
        .map { "\(nom.string(from: $0)) = \(f.string(from: $0))" }
    return "\(nom.string(from: d)) \(jour). Les sept jours suivants : \(jours.joined(separator: ", "))"
}

func analyser(_ texte: String, _ jour: String, _ consignes: String, _ lexique: String) async throws -> PageLue {
    let session = LanguageModelSession(instructions: consignes)
    let invite = """
    Date du jour : \(semaine(jour)).
    Noms connus (aide à la lecture) : \(lexique)

    Texte de la page :
    \(texte)
    """
    return try await session.respond(to: invite, generating: PageLue.self).content
}

func compacte(_ s: String) -> String {
    s.lowercased().filter { $0.isLetter || $0.isNumber }
}

/// Une date d'en-tête n'est gardée que si la première ligne du fragment commence par une date écrite.
func enTete(_ f: FragmentLu) -> Any {
    let premiere = f.texte.split(separator: "\n").first.map(String.init) ?? ""
    let datee = premiere.range(of: #"^\s*(\d{1,2}\s*[/.-]\s*\d{1,2}|\d{4}-\d{2}-\d{2}|(lun|mar|mer|jeu|ven|sam|dim)\w*\s+\d{1,2})"#,
                               options: [.regularExpression, .caseInsensitive]) != nil
    return datee ? vide(f.date_ecrite) : NSNull()
}

func structurer() async {
    exigerModele()
    let e = entree()
    let texte = e["texte"] as? String ?? ""
    let jour = e["aujourdhui"] as? String ?? ""
    let consignes = e["consignes"] as? String ?? ""
    let lexique = (e["lexique"] as? [String] ?? []).prefix(120).joined(separator: ", ")
    do {
        let page = try await analyser(texte, jour, consignes, lexique)
        var lus = page.fragments
        // Le petit modèle oublie parfois une ligne : les lignes absentes sont relues à part.
        let couvert = compacte(lus.map(\.texte).joined())
        let oubliees = texte.split(separator: "\n").map(String.init)
            .filter { !compacte($0).isEmpty && !couvert.contains(compacte($0)) }
        if !oubliees.isEmpty && !lus.isEmpty {
            lus += (try? await analyser(oubliees.joined(separator: "\n"), jour, consignes, lexique).fragments) ?? []
        }
        var fragments: [[String: Any]] = []
        for f in lus {
            fragments.append([
                "nature": ["tache", "rdv", "information"].contains(f.nature) ? f.nature : "information",
                "texte": f.texte, "date_ecrite": enTete(f), "sujet": f.sujet,
                "personnes": f.personnes,
                "taches": f.taches.map { ["action": $0.action, "echeance": vide($0.echeance)] },
                "rdv": f.rdv.map { ["objet": $0.objet, "date": $0.date, "heure": vide($0.heure),
                                    "duree_min": $0.duree_min > 0 ? ($0.duree_min as Any) : NSNull(), "lieu": vide($0.lieu)] },
            ])
        }
        var sortie: [String: Any] = ["fragments": fragments]
        if let r = page.reunion, !r.participants.isEmpty, !r.objet.trimmingCharacters(in: .whitespaces).isEmpty {
            sortie["reunion"] = ["objet": r.objet, "participants": r.participants]
        }
        sortir(sortie)
    } catch {
        erreur("Apple Intelligence : \(error.localizedDescription)")
    }
}

func arbitrer() async {
    exigerModele()
    let e = entree()
    let themes = (e["themes"] as? [[String: Any]] ?? []).map {
        "- \($0["cle"] ?? "") : \($0["nom"] ?? "") — \($0["description"] ?? "")"
    }.joined(separator: "\n")
    var blocs: [String] = []
    for f in e["fragments"] as? [[String: Any]] ?? [] {
        let cands = (f["candidats"] as? [[String: Any]] ?? []).map { "  · \($0["code"] ?? "") = \($0["libelle"] ?? "")" }
        blocs.append("Fragment \(f["id"] ?? 0) :\n\(f["texte"] ?? "")\nCandidats :\n\(cands.joined(separator: "\n"))")
    }
    let session = LanguageModelSession(instructions: """
    Tu ranges des notes manuscrites. Pour chaque fragment, choisis un dossier parmi ses candidats (ou « aucun ») \
    et un thème parmi la liste. La certitude est basse si le texte ne permet pas de trancher.
    """)
    do {
        let r = try await session.respond(to: "Thèmes :\n\(themes)\n\n\(blocs.joined(separator: "\n\n"))",
                                          generating: Arbitrage.self).content
        sortir(["choix": r.choix.map { ["id": $0.id, "dossier": $0.dossier, "theme": $0.theme,
                                        "certitude": max(0, min(1, $0.certitude))] }])
    } catch {
        erreur("Apple Intelligence : \(error.localizedDescription)")
    }
}

func rediger() async {
    exigerModele()
    let e = entree()
    let session = LanguageModelSession(instructions: e["consignes"] as? String ?? "")
    let participants = (e["participants"] as? [String] ?? []).joined(separator: ", ")
    let invite = """
    Objet : \(e["objet"] ?? "")
    Date : \(e["date"] ?? "")
    Participants : \(participants)

    Notes :
    \(e["texte"] ?? "")
    """
    do {
        sortir(["texte": try await session.respond(to: invite).content])
    } catch {
        erreur("Apple Intelligence : \(error.localizedDescription)")
    }
}

// MARK: - CoreLocation

func adresse(_ p: CLPlacemark) -> String {
    [p.name, p.postalCode, p.locality, p.country].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", ")
}

func geocode(_ texte: String) async {
    do {
        let lieux = try await CLGeocoder().geocodeAddressString(texte)
        guard let p = lieux.first, let loc = p.location else { erreur("adresse introuvable : \(texte)") }
        sortir(["adresse": adresse(p), "lat": loc.coordinate.latitude, "lon": loc.coordinate.longitude])
    } catch {
        erreur("adresse introuvable : \(texte)")
    }
}

final class Localisateur: NSObject, CLLocationManagerDelegate {
    let gestionnaire = CLLocationManager()
    var position: CLLocation?
    var refus = false

    override init() {
        super.init()
        gestionnaire.delegate = self
        gestionnaire.desiredAccuracy = kCLLocationAccuracyHundredMeters
    }

    func locationManagerDidChangeAuthorization(_ m: CLLocationManager) {
        switch m.authorizationStatus {
        case .denied, .restricted: refus = true
        case .authorizedAlways: m.requestLocation()
        default: break
        }
    }

    func locationManager(_ m: CLLocationManager, didUpdateLocations l: [CLLocation]) { position = l.last }
    func locationManager(_ m: CLLocationManager, didFailWithError e: Error) {
        if (e as? CLError)?.code == .denied { refus = true }
    }
}

func ici() {
    let loc = Localisateur()
    if loc.gestionnaire.authorizationStatus == .notDetermined {
        loc.gestionnaire.requestWhenInUseAuthorization()
    } else {
        loc.gestionnaire.requestLocation()
    }
    let fin = Date().addingTimeInterval(15)
    while loc.position == nil && !loc.refus && Date() < fin {
        RunLoop.current.run(until: Date().addingTimeInterval(0.2))
    }
    if loc.refus {
        erreur("accès à la position refusé : l'autoriser dans Réglages Système, Confidentialité et sécurité, Service de localisation")
    }
    guard let p = loc.position else { erreur("position introuvable en 15 s") }
    var texte = ""
    var fini = false
    CLGeocoder().reverseGeocodeLocation(p) { lieux, _ in
        if let lieu = lieux?.first { texte = adresse(lieu) }
        fini = true
    }
    let limite = Date().addingTimeInterval(5)
    while !fini && Date() < limite { RunLoop.current.run(until: Date().addingTimeInterval(0.1)) }
    sortir(["adresse": texte, "lat": p.coordinate.latitude, "lon": p.coordinate.longitude])
}

// MARK: - Aiguillage

let args = CommandLine.arguments
guard args.count >= 2 else {
    erreur("usage : trifold-outils ocr | agenda | calendriers | evenement | retire | disponible | structurer | arbitrer | rediger | geocode | ici")
}
switch args[1] {
case "calendriers": calendriers()
case "evenement":
    guard args.count >= 9 else { erreur("usage : evenement <titre> <date> <heure|-> <minutes> <calendrier|-> <lieu|-> <notes>") }
    evenement(Array(args[2...8]))
case "retire":
    guard args.count >= 3 else { erreur("usage : retire <id>") }
    retire(args[2])
case "ocr":
    guard args.count >= 3 else { erreur("usage : ocr <image>") }
    ocr(args[2])
case "agenda":
    guard args.count >= 4 else { erreur("usage : agenda <debut> <fin>") }
    agenda(args[2], args[3])
case "disponible": disponible()
case "structurer": await structurer()
case "arbitrer": await arbitrer()
case "rediger": await rediger()
case "geocode":
    guard args.count >= 3 else { erreur("usage : geocode <adresse>") }
    await geocode(args[2...].joined(separator: " "))
case "ici": ici()
default: erreur("commande inconnue : \(args[1])")
}
