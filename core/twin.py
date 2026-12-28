"""İzleme İkizini Bul: seçilen 5 yapıma göre 3 öneri ve Türkiye'den bir il/ilçe.

İkizin yeri istendiği gibi rastgeledir; aynı kişi aynı 5 yapımı seçerse aynı yer ve aynı öneriler
çıksın diye rastgelelik seçimden türetilen bir tohumla yapılır. Öneriler ise gerçektir: seçilen
yapımların türleri, yönetmenleri ve başrol oyuncuları, bu yapımları izlemiş başka kişilerin yüksek
puan verdikleri ve yapımın bilinirliği tartılarak bulunur.
"""
import hashlib
import math
import random
from collections import Counter

from django.db.models import Count, F, Q

from .models import Credit, Review, Title, TitleState, WatchlistItem

PICKS = 5
RECS = 3

# il | enlem | boylam | ilçeler
_PROVINCES = """
Adana|37.00|35.32|Seyhan,Yüreğir,Çukurova,Sarıçam,Ceyhan,Kozan,İmamoğlu,Karataş,Pozantı,Aladağ,Feke,Saimbeyli,Tufanbeyli,Yumurtalık,Karaisalı
Adıyaman|37.76|38.28|Merkez,Kahta,Besni,Gölbaşı,Gerger,Samsat,Çelikhan,Sincik,Tut
Afyonkarahisar|38.76|30.54|Merkez,Sandıklı,Dinar,Bolvadin,Emirdağ,Sinanpaşa,Çay,İhsaniye,Şuhut,Dazkırı,İscehisar,Sultandağı,Başmakçı,Bayat,Çobanlar,Evciler,Hocalar,Kızılören
Ağrı|39.72|43.05|Merkez,Doğubayazıt,Patnos,Diyadin,Eleşkirt,Tutak,Hamur,Taşlıçay
Amasya|40.65|35.83|Merkez,Merzifon,Suluova,Taşova,Gümüşhacıköy,Göynücek,Hamamözü
Ankara|39.93|32.86|Çankaya,Keçiören,Yenimahalle,Mamak,Etimesgut,Sincan,Altındağ,Pursaklar,Gölbaşı,Polatlı,Beypazarı,Kahramankazan,Elmadağ,Çubuk,Haymana,Kızılcahamam,Nallıhan,Şereflikoçhisar,Ayaş,Güdül,Bala,Akyurt,Kalecik,Çamlıdere,Evren
Antalya|36.89|30.71|Muratpaşa,Kepez,Konyaaltı,Döşemealtı,Aksu,Alanya,Manavgat,Serik,Kemer,Kaş,Kumluca,Finike,Demre,Elmalı,Gazipaşa,Korkuteli,Akseki,Gündoğmuş,İbradı
Artvin|41.18|41.82|Merkez,Hopa,Arhavi,Borçka,Şavşat,Yusufeli,Ardanuç,Murgul,Kemalpaşa
Aydın|37.85|27.84|Efeler,Nazilli,Söke,Kuşadası,Didim,Çine,Germencik,İncirliova,Koçarlı,Kuyucak,Sultanhisar,Yenipazar,Bozdoğan,Karacasu,Köşk,Buharkent,Karpuzlu
Balıkesir|39.65|27.88|Karesi,Altıeylül,Bandırma,Edremit,Ayvalık,Burhaniye,Gönen,Bigadiç,Dursunbey,Erdek,Gömeç,Havran,İvrindi,Kepsut,Manyas,Marmara,Savaştepe,Sındırgı,Susurluk,Balya
Bilecik|40.14|29.98|Merkez,Bozüyük,Osmaneli,Söğüt,Pazaryeri,Gölpazarı,Yenipazar,İnhisar
Bingöl|38.88|40.50|Merkez,Genç,Solhan,Karlıova,Kiğı,Adaklı,Yayladere,Yedisu
Bitlis|38.40|42.11|Merkez,Tatvan,Ahlat,Adilcevaz,Güroymak,Hizan,Mutki
Bolu|40.73|31.61|Merkez,Gerede,Mudurnu,Göynük,Mengen,Yeniçağa,Dörtdivan,Seben,Kıbrıscık
Burdur|37.72|30.29|Merkez,Bucak,Gölhisar,Yeşilova,Tefenni,Ağlasun,Karamanlı,Çavdır,Altınyayla,Kemer,Çeltikçi
Bursa|40.19|29.06|Osmangazi,Nilüfer,Yıldırım,Gemlik,İnegöl,Mudanya,Mustafakemalpaşa,Orhangazi,Karacabey,Gürsu,Kestel,İznik,Yenişehir,Orhaneli,Keles,Büyükorhan,Harmancık
Çanakkale|40.15|26.41|Merkez,Gelibolu,Biga,Çan,Ayvacık,Bozcaada,Gökçeada,Eceabat,Ezine,Lapseki,Bayramiç,Yenice
Çankırı|40.60|33.62|Merkez,Çerkeş,Ilgaz,Şabanözü,Orta,Kurşunlu,Eldivan,Atkaracalar,Bayramören,Kızılırmak,Korgun,Yapraklı
Çorum|40.55|34.95|Merkez,Sungurlu,Osmancık,İskilip,Alaca,Bayat,Kargı,Mecitözü,Ortaköy,Dodurga,Laçin,Oğuzlar,Uğurludağ,Boğazkale
Denizli|37.78|29.09|Pamukkale,Merkezefendi,Çivril,Acıpayam,Tavas,Sarayköy,Buldan,Honaz,Çal,Bozkurt,Çameli,Güney,Kale,Babadağ,Beyağaç,Baklan,Bekilli,Çardak,Serinhisar
Diyarbakır|37.91|40.24|Bağlar,Kayapınar,Sur,Yenişehir,Bismil,Ergani,Silvan,Çermik,Çınar,Çüngüş,Dicle,Eğil,Hani,Hazro,Kocaköy,Kulp,Lice
Edirne|41.68|26.56|Merkez,Keşan,Uzunköprü,İpsala,Havsa,Enez,Meriç,Lalapaşa,Süloğlu
Elazığ|38.67|39.22|Merkez,Kovancılar,Karakoçan,Palu,Baskil,Maden,Sivrice,Arıcak,Ağın,Alacakaya,Keban
Erzincan|39.75|39.49|Merkez,Tercan,Üzümlü,Refahiye,Kemah,Kemaliye,İliç,Çayırlı,Otlukbeli
Erzurum|39.90|41.27|Yakutiye,Palandöken,Aziziye,Oltu,Horasan,Pasinler,Hınıs,İspir,Tortum,Aşkale,Karayazı,Narman,Olur,Şenkaya,Tekman,Uzundere,Pazaryolu,Köprüköy,Karaçoban,Çat
Eskişehir|39.78|30.52|Odunpazarı,Tepebaşı,Sivrihisar,Çifteler,Seyitgazi,Alpu,Mihalıççık,Mahmudiye,Beylikova,İnönü,Günyüzü,Han,Mihalgazi,Sarıcakaya
Gaziantep|37.07|37.38|Şahinbey,Şehitkamil,Oğuzeli,Nizip,İslahiye,Nurdağı,Araban,Yavuzeli,Karkamış
Giresun|40.91|38.39|Merkez,Bulancak,Espiye,Eynesil,Görele,Keşap,Tirebolu,Şebinkarahisar,Alucra,Dereli,Piraziz,Yağlıdere,Güce,Çamoluk,Çanakçı,Doğankent
Gümüşhane|40.46|39.48|Merkez,Kelkit,Şiran,Torul,Kürtün,Köse
Hakkari|37.58|43.74|Merkez,Yüksekova,Şemdinli,Çukurca,Derecik
Hatay|36.20|36.16|Antakya,İskenderun,Defne,Dörtyol,Samandağ,Kırıkhan,Reyhanlı,Arsuz,Altınözü,Hassa,Payas,Erzin,Yayladağı,Belen,Kumlu
Isparta|37.76|30.55|Merkez,Eğirdir,Yalvaç,Şarkikaraağaç,Gelendost,Keçiborlu,Senirkent,Sütçüler,Uluborlu,Atabey,Gönen,Aksu,Yenişarbademli
Mersin|36.81|34.64|Akdeniz,Mezitli,Toroslar,Yenişehir,Tarsus,Erdemli,Silifke,Anamur,Mut,Gülnar,Bozyazı,Aydıncık,Çamlıyayla
İstanbul|41.01|28.98|Kadıköy,Beşiktaş,Üsküdar,Fatih,Beyoğlu,Şişli,Bakırköy,Ataşehir,Maltepe,Kartal,Pendik,Sarıyer,Beykoz,Eyüpsultan,Esenyurt,Bağcılar,Bahçelievler,Küçükçekmece,Başakşehir,Avcılar,Beylikdüzü,Büyükçekmece,Çatalca,Silivri,Sancaktepe,Sultanbeyli,Tuzla,Ümraniye,Çekmeköy,Zeytinburnu,Güngören,Esenler,Gaziosmanpaşa,Sultangazi,Bayrampaşa,Kağıthane,Arnavutköy,Adalar,Şile
İzmir|38.42|27.14|Konak,Karşıyaka,Bornova,Buca,Bayraklı,Çiğli,Gaziemir,Karabağlar,Balçova,Narlıdere,Güzelbahçe,Urla,Çeşme,Seferihisar,Menderes,Torbalı,Tire,Ödemiş,Bergama,Dikili,Foça,Aliağa,Menemen,Kemalpaşa,Bayındır,Kiraz,Beydağ,Karaburun,Selçuk,Kınık
Kars|40.60|43.10|Merkez,Sarıkamış,Kağızman,Selim,Digor,Arpaçay,Akyaka,Susuz
Kastamonu|41.38|33.78|Merkez,Tosya,Taşköprü,Cide,İnebolu,Araç,Daday,Devrekani,Abana,Bozkurt,Küre,Azdavay,Ağlı,Doğanyurt,Hanönü,İhsangazi,Pınarbaşı,Seydiler,Şenpazar,Çatalzeytin
Kayseri|38.72|35.49|Melikgazi,Kocasinan,Talas,Develi,Yahyalı,Bünyan,Pınarbaşı,Tomarza,İncesu,Sarıoğlan,Sarız,Yeşilhisar,Felahiye,Hacılar,Akkışla,Özvatan
Kırklareli|41.73|27.22|Merkez,Lüleburgaz,Babaeski,Vize,Pınarhisar,Demirköy,Pehlivanköy,Kofçaz
Kırşehir|39.15|34.16|Merkez,Kaman,Mucur,Çiçekdağı,Akpınar,Akçakent,Boztepe
Kocaeli|40.77|29.92|İzmit,Gebze,Darıca,Çayırova,Dilovası,Körfez,Derince,Gölcük,Karamürsel,Kartepe,Başiskele,Kandıra
Konya|37.87|32.48|Selçuklu,Meram,Karatay,Ereğli,Akşehir,Beyşehir,Seydişehir,Cihanbeyli,Ilgın,Kulu,Karapınar,Sarayönü,Çumra,Bozkır,Kadınhanı,Hadim,Doğanhisar,Yunak,Altınekin,Emirgazi,Güneysınır,Halkapınar,Taşkent,Tuzlukçu,Akören,Ahırlı,Derbent,Derebucak,Hüyük,Yalıhüyük,Çeltik
Kütahya|39.42|29.98|Merkez,Tavşanlı,Simav,Gediz,Emet,Domaniç,Altıntaş,Hisarcık,Aslanapa,Şaphane,Pazarlar,Çavdarhisar,Dumlupınar
Malatya|38.35|38.31|Battalgazi,Yeşilyurt,Doğanşehir,Akçadağ,Darende,Hekimhan,Pütürge,Arapgir,Arguvan,Doğanyol,Kale,Kuluncak,Yazıhan
Manisa|38.61|27.43|Şehzadeler,Yunusemre,Akhisar,Turgutlu,Salihli,Soma,Alaşehir,Saruhanlı,Kula,Kırkağaç,Demirci,Sarıgöl,Gördes,Selendi,Ahmetli,Gölmarmara,Köprübaşı
Kahramanmaraş|37.58|36.94|Onikişubat,Dulkadiroğlu,Elbistan,Afşin,Göksun,Pazarcık,Türkoğlu,Andırın,Çağlayancerit,Ekinözü,Nurhak
Mardin|37.31|40.74|Artuklu,Kızıltepe,Midyat,Nusaybin,Derik,Mazıdağı,Ömerli,Savur,Dargeçit,Yeşilli
Muğla|37.22|28.36|Menteşe,Bodrum,Fethiye,Marmaris,Milas,Datça,Dalaman,Ortaca,Köyceğiz,Ula,Yatağan,Kavaklıdere,Seydikemer
Muş|38.74|41.49|Merkez,Bulanık,Malazgirt,Varto,Hasköy,Korkut
Nevşehir|38.62|34.71|Merkez,Ürgüp,Avanos,Gülşehir,Hacıbektaş,Kozaklı,Derinkuyu,Acıgöl
Niğde|37.97|34.68|Merkez,Bor,Ulukışla,Çamardı,Çiftlik,Altunhisar
Ordu|40.98|37.88|Altınordu,Ünye,Fatsa,Perşembe,Korgan,Kumru,Gölköy,Mesudiye,Aybastı,Akkuş,Gürgentepe,Gülyalı,Kabadüz,Kabataş,Çamaş,Çatalpınar,Çaybaşı,İkizce,Ulubey
Rize|41.02|40.52|Merkez,Çayeli,Ardeşen,Pazar,Fındıklı,Güneysu,İkizdere,Kalkandere,Çamlıhemşin,Hemşin,Derepazarı,İyidere
Sakarya|40.78|30.40|Adapazarı,Serdivan,Erenler,Arifiye,Hendek,Akyazı,Sapanca,Karasu,Geyve,Pamukova,Kaynarca,Kocaali,Ferizli,Söğütlü,Taraklı,Karapürçek
Samsun|41.29|36.33|İlkadım,Atakum,Canik,Tekkeköy,Bafra,Çarşamba,Terme,Vezirköprü,Havza,Kavak,Ladik,Alaçam,Asarcık,Ayvacık,Ondokuzmayıs,Salıpazarı,Yakakent
Siirt|37.93|41.94|Merkez,Kurtalan,Baykan,Eruh,Pervari,Şirvan,Tillo
Sinop|42.03|35.15|Merkez,Boyabat,Gerze,Ayancık,Durağan,Türkeli,Erfelek,Saraydüzü,Dikmen
Sivas|39.75|37.02|Merkez,Şarkışla,Suşehri,Zara,Gemerek,Yıldızeli,Divriği,Kangal,Gürün,Hafik,İmranlı,Koyulhisar,Altınyayla,Doğanşar,Gölova,Ulaş,Akıncılar
Tekirdağ|40.98|27.51|Süleymanpaşa,Çorlu,Çerkezköy,Kapaklı,Ergene,Saray,Malkara,Hayrabolu,Şarköy,Muratlı,Marmaraereğlisi
Tokat|40.31|36.55|Merkez,Erbaa,Niksar,Turhal,Zile,Reşadiye,Almus,Artova,Pazar,Sulusaray,Yeşilyurt,Başçiftlik
Trabzon|41.00|39.72|Ortahisar,Akçaabat,Araklı,Arsin,Of,Sürmene,Vakfıkebir,Yomra,Maçka,Beşikdüzü,Çaykara,Tonya,Düzköy,Şalpazarı,Köprübaşı,Dernekpazarı,Hayrat,Çarşıbaşı
Tunceli|39.11|39.55|Merkez,Pertek,Ovacık,Hozat,Mazgirt,Nazımiye,Pülümür,Çemişgezek
Şanlıurfa|37.17|38.79|Eyyübiye,Haliliye,Karaköprü,Siverek,Viranşehir,Suruç,Birecik,Akçakale,Ceylanpınar,Harran,Bozova,Halfeti,Hilvan
Uşak|38.68|29.41|Merkez,Banaz,Eşme,Sivaslı,Ulubey,Karahallı
Van|38.49|43.38|İpekyolu,Tuşba,Edremit,Erciş,Muradiye,Özalp,Başkale,Gevaş,Gürpınar,Çaldıran,Saray,Çatak,Bahçesaray
Yozgat|39.82|34.81|Merkez,Sorgun,Akdağmadeni,Boğazlıyan,Yerköy,Sarıkaya,Şefaatli,Çayıralan,Çekerek,Kadışehri,Saraykent,Aydıncık,Çandır,Yenifakılı
Zonguldak|41.45|31.79|Merkez,Ereğli,Çaycuma,Devrek,Alaplı,Gökçebey,Kilimli,Kozlu
Aksaray|38.37|34.03|Merkez,Ortaköy,Eskil,Gülağaç,Güzelyurt,Sarıyahşi,Ağaçören,Sultanhanı
Bayburt|40.26|40.23|Merkez,Aydıntepe,Demirözü
Karaman|37.18|33.22|Merkez,Ermenek,Ayrancı,Kazımkarabekir,Başyayla,Sarıveliler
Kırıkkale|39.85|33.51|Merkez,Keskin,Delice,Yahşihan,Bahşılı,Balışeyh,Çelebi,Karakeçili,Sulakyurt
Batman|37.89|41.13|Merkez,Kozluk,Sason,Beşiri,Gercüş,Hasankeyf
Şırnak|37.52|42.46|Merkez,Cizre,Silopi,İdil,Uludere,Beytüşşebap,Güçlükonak
Bartın|41.64|32.34|Merkez,Amasra,Ulus,Kurucaşile
Ardahan|41.11|42.70|Merkez,Göle,Çıldır,Hanak,Posof,Damal
Iğdır|39.92|44.04|Merkez,Aralık,Tuzluca,Karakoyunlu
Yalova|40.65|29.27|Merkez,Çınarcık,Altınova,Armutlu,Çiftlikköy,Termal
Karabük|41.20|32.62|Merkez,Safranbolu,Eskipazar,Yenice,Eflani,Ovacık
Kilis|36.72|37.12|Merkez,Elbeyli,Musabeyli,Polateli
Osmaniye|37.07|36.25|Merkez,Kadirli,Düziçi,Bahçe,Toprakkale,Hasanbeyli,Sumbas
Düzce|40.84|31.16|Merkez,Akçakoca,Kaynaşlı,Gölyaka,Gümüşova,Cumayeri,Çilimli,Yığılca
"""


def _parse(text):
    rows = []
    for line in text.strip().splitlines():
        name, lat, lon, districts = line.split("|")
        rows.append((name, float(lat), float(lon), districts.split(",")))
    return rows


PROVINCES = _parse(_PROVINCES)
# Her ilçe bir kez: kalabalık iller (çok ilçeli) biraz daha sık çıkar, bu da gerçeğe yakın
PLACES = [(il, ilce, lat, lon) for il, lat, lon, districts in PROVINCES for ilce in districts]


def seeded_random(user_id, ids):
    """Aynı kişi aynı 5 yapımı seçince aynı sonuç çıksın."""
    key = f"{user_id}:{','.join(str(i) for i in sorted(ids))}".encode()
    return random.Random(int(hashlib.sha256(key).hexdigest()[:16], 16))


def pick_place(rng):
    il, ilce, lat, lon = rng.choice(PLACES)
    label = f"{il} Merkez" if ilce == "Merkez" else f"{ilce}, {il}"
    return {"il": il, "ilce": ilce, "label": label, "lat": lat, "lon": lon}


def poster(url, size):
    return url.replace("/w500/", f"/{size}/") if url else ""


def kind_label(title):
    return "Anime" if title.is_anime else title.get_kind_display()


def watched_titles(user, limit=600):
    """Seçim ekranı için izledikleri: önce yüksek puanlılar, sonra en son izlenenler."""
    states = (TitleState.objects.filter(user=user, watched=True).select_related("title")
              .order_by(F("rating").desc(nulls_last=True), "-updated_at")[:limit])
    return [{
        "id": s.title_id,
        "name": s.title.name,
        "year": s.title.year_label if s.title.year else "",
        "kind": kind_label(s.title),
        "poster": s.title.poster_small,
        "hue": s.title.hue,
        "rating": s.rating or 0,
    } for s in states]


def seen_ids(user):
    """Öneride çıkmaması gerekenler: izledikleri, puanladıkları, günlüğe yazdıkları, izleyecekleri."""
    ids = set(TitleState.objects.filter(user=user).filter(Q(watched=True) | Q(rating__isnull=False))
              .values_list("title_id", flat=True))
    ids |= set(Review.objects.filter(user=user).values_list("title_id", flat=True))
    ids |= set(WatchlistItem.objects.filter(user=user).values_list("title_id", flat=True))
    return ids


def _franchise(name):
    """"Yüzüklerin Efendisi: İki Kule" ile "Yüzüklerin Efendisi: Kralın Dönüşü" aynı seriden sayılsın."""
    head = name.split(":")[0].split(" - ")[0].strip().lower()
    return " ".join(head.split()[:3])


def recommend(user, picks, rng, count=RECS):
    """Seçilen yapımlara en çok benzeyen, kişinin henüz görmediği yapımlardan `count` tanesi."""
    pick_ids = [t.id for t in picks]
    seen = seen_ids(user) | set(pick_ids)

    weights = Counter(g.id for t in picks for g in t.genres.all())
    kinds = {t.kind for t in picks}
    anime = sum(t.is_anime for t in picks)
    years = sorted(t.year for t in picks if t.year)
    mid_year = years[len(years) // 2] if years else None

    base = Title.objects.exclude(poster_url="").exclude(id__in=seen).filter(kind__in=kinds)
    if anime == 0:
        base = base.filter(is_anime=False)
    elif anime >= 3:
        base = base.filter(is_anime=True)

    # Seçilenlerin yönetmenleri / yaratıcıları ve ilk dört oyuncusu başka hangi yapımlarda var?
    people_of = _key_people(pick_ids)
    people = set().union(*people_of.values())
    linked = Counter(Credit.objects.filter(person_id__in=people).exclude(title_id__in=seen)
                     .values_list("title_id", flat=True)) if people else Counter()

    min_votes = 300 if kinds == {Title.FILM} else 120
    pool = {}
    top_genres = [g for g, _ in weights.most_common(4)]
    if top_genres:
        for t in (base.filter(genres__in=top_genres, vote_count__gte=min_votes).distinct()
                  .order_by("-vote_count")[:500]):
            pool[t.id] = t
    for t in base.filter(id__in=[i for i, _ in linked.most_common(300)], vote_count__gte=40):
        pool[t.id] = t
    if len(pool) < count * 4:  # türü az bilinen seçimler: en bilinen yapımlarla tamamla
        for t in base.order_by("-vote_count")[:200]:
            pool.setdefault(t.id, t)
    if not pool:
        return []

    genre_map = {}
    for tid, gid in Title.genres.through.objects.filter(title_id__in=list(pool)).values_list("title_id", "genre_id"):
        genre_map.setdefault(tid, set()).add(gid)
    people_of.update(_key_people(list(pool)))
    pick_genres = {t.id: {g.id for g in t.genres.all()} for t in picks}

    def closest(t):
        """Adayın seçilen beş yapımdan en çok benzediği; türü de ekibi de hiçbiriyle örtüşmüyorsa None."""
        genres, crew = genre_map.get(t.id, set()), people_of.get(t.id, set())
        best, best_s = None, 0.0
        for pick in picks:
            g = pick_genres[pick.id]
            s = len(genres & g) / math.sqrt(max(len(genres), 1) * max(len(g), 1))
            s += 0.6 * min(len(crew & people_of.get(pick.id, set())), 3)
            if s and pick.kind == t.kind:
                s += 0.2
            if s > best_s:
                best, best_s = pick, s
        return best

    # Bu yapımlardan en az ikisini izlemiş başka kişilerin 8 ve üstü puan verdikleri
    others = (TitleState.objects.filter(title_id__in=pick_ids, watched=True).exclude(user=user)
              .values("user").annotate(n=Count("pk")).filter(n__gte=2).values_list("user", flat=True))
    liked = Counter(TitleState.objects.filter(user__in=list(others), rating__gte=8, title_id__in=list(pool))
                    .values_list("title_id", flat=True))

    def score(t):
        genres = genre_map.get(t.id, set())
        s = 1.6 * sum(weights[g] for g in genres) / (len(picks) * math.sqrt(max(len(genres), 1)))
        s += 0.35 * min(linked[t.id], 3) + 0.3 * min(liked[t.id], 3)
        s += 0.18 * math.log10(t.vote_count + 10)
        if mid_year and t.year and abs(t.year - mid_year) <= 8:
            s += 0.15
        if anime and t.is_anime:
            s += 0.2 * anime / len(picks)
        return s

    ranked = sorted(pool.values(), key=score, reverse=True)[:30]
    best = score(ranked[0])
    weighted = [(t, math.exp((score(t) - best) / 0.18)) for t in ranked]
    chosen, families, directors, sources = [], set(), set(), set()
    # Önce her öneri ayrı bir seçimden gelsin (beşinden ikisi Marvel diye üç Marvel çıkmasın); yetmezse serbest
    for spread in (True, False):
        candidates = [(t, w) for t, w in weighted if t not in chosen]
        while candidates and len(chosen) < count:
            total = sum(w for _, w in candidates)
            x, acc = rng.random() * total, 0.0
            for k, (t, w) in enumerate(candidates):
                acc += w
                if acc >= x:
                    break
            t, _ = candidates.pop(k)
            family = _franchise(t.name)
            director = t.director.split(",")[0].strip().lower()
            if family in families or (director and director in directors):
                continue
            t.because = closest(t)
            if spread and t.because and t.because.id in sources:
                continue
            chosen.append(t)
            families.add(family)
            if t.because:
                sources.add(t.because.id)
            if director:
                directors.add(director)
    return chosen


def _key_people(title_ids):
    """Yapım başına yönetmen / yaratıcı ve ilk dört oyuncu."""
    out = {}
    rows = (Credit.objects.filter(title_id__in=title_ids)
            .filter(Q(role__in=[Credit.DIRECTOR, Credit.CREATOR]) | Q(role=Credit.CAST, order__lt=4))
            .values_list("title_id", "person_id"))
    for tid, pid in rows:
        out.setdefault(tid, set()).add(pid)
    return out


def rec_json(t):
    genres = [g.name for g in t.genres.all()][:2]
    because = getattr(t, "because", None)
    return {
        "id": t.id,
        "name": t.name,
        "year": t.year_label if t.year else "",
        "kind": kind_label(t),
        "genres": genres,
        "poster": poster(t.poster_url, "w342"),
        "hue": t.hue,
        "url": t.get_absolute_url(),
        "because": {"name": because.name, "poster": poster(because.poster_url, "w92"), "hue": because.hue} if because else None,
    }
