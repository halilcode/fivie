"""Geliştirme için örnek veri yükler: yapımlar, örnek kullanıcılar, puanlar, incelemeler ve listeler.

Kullanım:  python manage.py seed           (mevcut örnek veriyi korur, eksikleri ekler)
           python manage.py seed --reset   (örnek kullanıcıları ve içeriklerini silip yeniden kurar)
"""

import random
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from core.models import tr_normalize
from core.models import (
    Comment, Favorite, Follow, Genre, ListItem, ListLike, Review, ReviewLike, Title,
    TitleState, UserList, WatchlistItem,
)

F, D = Title.FILM, Title.SERIES

# (tür, ad, orijinal ad, yıl, bitiş, yönetmen/yaratıcı, oyuncular, süre/sezon, ülke, türler, özet, kalite)
TITLES = [
    (F, "Babam ve Oğlum", "", 2005, None, "Çağan Irmak", "Çetin Tekindor, Fikret Kuşkan, Hümeyra", 108, "Türkiye", ["Dram"],
     "Yıllar önce baba evinden kopan bir oğul, küçük oğluyla birlikte Ege'deki çiftliğe geri döner. Kırgınlıklar, söylenemeyenler ve geç kalmış bir barışma.", 9.0),
    (F, "Eşkıya", "", 1996, None, "Yavuz Turgul", "Şener Şen, Uğur Yücel, Sermin Hürmeriç", 128, "Türkiye", ["Dram", "Suç"],
     "Otuz beş yıl hapis yattıktan sonra çıkan yaşlı bir eşkıya, ihanetin izini sürerken kendini İstanbul'un acımasız sokaklarında bulur.", 8.8),
    (F, "Vizontele", "", 2001, None, "Yılmaz Erdoğan, Ömer Faruk Sorak", "Yılmaz Erdoğan, Demet Akbağ, Altan Erkekli", 110, "Türkiye", ["Komedi", "Dram"],
     "Hakkari'nin küçük bir ilçesine ilk televizyon geliyor. Kasabanın tamircisi bu işi kendi bildiği yoldan çözmeye kararlıdır.", 8.0),
    (F, "G.O.R.A.", "", 2004, None, "Ömer Faruk Sorak", "Cem Yılmaz, Özge Özberk, Rasim Öztekin", 127, "Türkiye", ["Komedi", "Bilim Kurgu"],
     "Halı satıcısı Arif, uzaylılar tarafından kaçırılıp G.O.R.A. gezegenine götürülür. Kurtulmak için tek silahı lafı ve şansıdır.", 7.8),
    (F, "Kış Uykusu", "", 2014, None, "Nuri Bilge Ceylan", "Haluk Bilginer, Melisa Sözen, Demet Akbağ", 196, "Türkiye", ["Dram"],
     "Kapadokya'da bir otel işleten emekli oyuncu, kış bastırdıkça karısı ve kız kardeşiyle olan ilişkilerinin çatlaklarıyla yüzleşir.", 8.4),
    (F, "Bir Zamanlar Anadolu'da", "", 2011, None, "Nuri Bilge Ceylan", "Muhammet Uzuner, Yılmaz Erdoğan, Taner Birsel", 157, "Türkiye", ["Dram", "Suç"],
     "Bir cesedin aranması için bozkırda geçen uzun bir gece; doktor, savcı ve komiserin sohbetlerinde yavaş yavaş açılan hayatlar.", 8.5),
    (F, "Ahlat Ağacı", "", 2018, None, "Nuri Bilge Ceylan", "Doğu Demirkol, Murat Cemcir, Bennu Yıldırımlar", 188, "Türkiye", ["Dram"],
     "Üniversiteyi bitirip memleketine dönen genç bir yazar adayı, kitabını bastırmaya çalışırken babasının borçlarıyla ve kendi hayalleriyle boğuşur.", 8.3),
    (F, "Mustang", "", 2015, None, "Deniz Gamze Ergüven", "Güneş Şensoy, Doğa Doğuşlu, Tuğba Sunguroğlu", 97, "Fransa, Türkiye", ["Dram"],
     "Karadeniz'de bir köyde beş kız kardeş, masum bir oyunun ardından eve kapatılır. Özgürlüğe duydukları özlem her şeyden güçlüdür.", 8.1),
    (F, "Hababam Sınıfı", "", 1975, None, "Ertem Eğilmez", "Kemal Sunal, Münir Özkul, Tarık Akan", 87, "Türkiye", ["Komedi"],
     "Özel bir lisenin en yaramaz sınıfı, yeni gelen sert ama sevecen müdür yardımcısıyla tanışınca işler hiç beklenmedik bir yöne döner.", 9.0),
    (F, "Selvi Boylum Al Yazmalım", "", 1977, None, "Atıf Yılmaz", "Türkan Şoray, Kadir İnanır, Ahmet Mekin", 90, "Türkiye", ["Dram", "Romantik"],
     "Bir kamyon şoförüne kaçan genç kadın, yıllar sonra iki farklı sevgi anlayışı arasında bir seçim yapmak zorunda kalır.", 8.7),
    (F, "Kelebeğin Rüyası", "", 2013, None, "Yılmaz Erdoğan", "Kıvanç Tatlıtuğ, Mert Fırat, Belçim Bilgin", 138, "Türkiye", ["Dram", "Romantik"],
     "1940'ların Zonguldak'ında hastalıkla mücadele eden iki genç şair, hem şiirlerini yayımlatmak hem de aynı kızın kalbini kazanmak için yarışır.", 7.9),
    (F, "Ayla", "", 2017, None, "Can Ulkay", "Çetin Tekindor, İsmail Hacıoğlu, Kim Seol", 125, "Türkiye", ["Dram", "Savaş"],
     "Kore Savaşı'nda bir Türk askeri, ailesini kaybetmiş küçük bir kız bulur ve ona bir isim verir. Ömür boyu sürecek bir bağın hikâyesi.", 8.3),
    (F, "Yedinci Koğuştaki Mucize", "", 2019, None, "Mehmet Ada Öztekin", "Aras Bulut İynemli, Nisa Sofiya Aksongur, Deniz Baysal", 132, "Türkiye", ["Dram"],
     "Haksız yere tutuklanan saf yürekli bir baba ve onu bekleyen küçük kızı. Koğuştakiler bu ikiliyi kavuşturmak için seferber olur.", 8.2),
    (F, "Kurak Günler", "", 2022, None, "Emin Alper", "Selahattin Paşalı, Ekin Koç, Erol Babaoğlu", 129, "Türkiye", ["Dram", "Gerilim"],
     "Küçük bir kasabaya atanan genç savcı, kuraklıkla kavrulan yerel siyasetin ve dedikodunun ağına yavaş yavaş yakalanır.", 7.7),
    (F, "Esaretin Bedeli", "The Shawshank Redemption", 1994, None, "Frank Darabont", "Tim Robbins, Morgan Freeman", 142, "ABD", ["Dram"],
     "İşlemediği bir suçtan ömür boyu hapse mahkûm edilen bir bankacı, yıllar içinde umudu ve dostluğu yeniden keşfeder.", 9.3),
    (F, "Baba", "The Godfather", 1972, None, "Francis Ford Coppola", "Marlon Brando, Al Pacino, James Caan", 175, "ABD", ["Suç", "Dram"],
     "Güçlü bir mafya ailesinin reisi yaşlanırken, aile işlerinden uzak duran küçük oğlu istemeye istemeye merkeze çekilir.", 9.2),
    (F, "Ucuz Roman", "Pulp Fiction", 1994, None, "Quentin Tarantino", "John Travolta, Uma Thurman, Samuel L. Jackson", 154, "ABD", ["Suç"],
     "Los Angeles'ın suç dünyasında birbirine dokunan hikâyeler: iki tetikçi, bir boksör, bir patronun karısı ve kayıp bir çanta.", 8.7),
    (F, "Matrix", "The Matrix", 1999, None, "Lana Wachowski, Lilly Wachowski", "Keanu Reeves, Laurence Fishburne, Carrie-Anne Moss", 136, "ABD", ["Bilim Kurgu", "Aksiyon"],
     "Gündüzleri yazılımcı, geceleri hacker olan Neo, yaşadığı dünyanın sandığı gibi olmadığını öğrenir.", 8.8),
    (F, "Başlangıç", "Inception", 2010, None, "Christopher Nolan", "Leonardo DiCaprio, Joseph Gordon-Levitt, Elliot Page", 148, "ABD, Birleşik Krallık", ["Bilim Kurgu", "Aksiyon"],
     "Rüyalara girip sır çalan bir ekip, bu kez tam tersini denemek zorundadır: birinin zihnine bir fikir yerleştirmek.", 8.7),
    (F, "Yıldızlararası", "Interstellar", 2014, None, "Christopher Nolan", "Matthew McConaughey, Anne Hathaway, Jessica Chastain", 169, "ABD, Birleşik Krallık", ["Bilim Kurgu", "Dram", "Macera"],
     "Dünya yaşanmaz hale gelirken bir grup kâşif, insanlığa yeni bir yuva bulmak için bir solucan deliğinden geçer.", 8.9),
    (F, "Geliş", "Arrival", 2016, None, "Denis Villeneuve", "Amy Adams, Jeremy Renner, Forest Whitaker", 116, "ABD", ["Bilim Kurgu", "Dram"],
     "Dünyanın dört bir yanına inen gizemli uzay gemileri karşısında bir dilbilimci, ziyaretçilerle iletişim kurmanın yolunu arar.", 8.3),
    (F, "Blade Runner 2049", "", 2017, None, "Denis Villeneuve", "Ryan Gosling, Harrison Ford, Ana de Armas", 164, "ABD", ["Bilim Kurgu", "Gizem"],
     "Genç bir blade runner, toplumu kaosa sürükleyebilecek, uzun süredir gömülü bir sırrın peşine düşer.", 8.2),
    (F, "Dune: Çöl Gezegeni", "Dune", 2021, None, "Denis Villeneuve", "Timothée Chalamet, Rebecca Ferguson, Oscar Isaac", 155, "ABD", ["Bilim Kurgu", "Macera"],
     "Soylu bir ailenin varisi, evrenin en değerli kaynağının çıkarıldığı tehlikeli çöl gezegenine yerleşmek zorunda kalır.", 8.1),
    (F, "Parazit", "Gisaengchung", 2019, None, "Bong Joon-ho", "Song Kang-ho, Choi Woo-shik, Park So-dam", 132, "Güney Kore", ["Gerilim", "Dram", "Komedi"],
     "Yoksul bir aile, zengin bir ailenin hayatına tek tek sızmanın yolunu bulur. Ta ki işler kontrolden çıkana kadar.", 8.8),
    (F, "Ruhların Kaçışı", "Sen to Chihiro no Kamikakushi", 2001, None, "Hayao Miyazaki", "Rumi Hiiragi, Miyu Irino", 125, "Japonya", ["Animasyon", "Fantastik"],
     "Taşınma yolunda ruhlar dünyasına düşen küçük Chihiro, anne babasını kurtarmak için gizemli bir hamamda çalışmaya başlar.", 9.0),
    (F, "Her Şey Her Yerde Aynı Anda", "Everything Everywhere All at Once", 2022, None, "Daniel Kwan, Daniel Scheinert", "Michelle Yeoh, Ke Huy Quan, Jamie Lee Curtis", 139, "ABD", ["Bilim Kurgu", "Komedi", "Aksiyon"],
     "Vergi derdiyle boğuşan bir çamaşırhane sahibi, kendini sonsuz sayıda paralel evrenin kaderini belirleyen bir maceranın ortasında bulur.", 8.2),
    (D, "Behzat Ç.: Bir Ankara Polisiyesi", "", 2010, 2013, "Serdar Akar", "Erdal Beşikçioğlu, Fatih Artman, Canan Ergüder", 3, "Türkiye", ["Suç", "Dram"],
     "Ankara'da kuralları kendi koyan, dağınık ama vicdanlı bir başkomiser ve ekibi; şehrin karanlık yüzünde iz süren polisiye.", 9.0),
    (D, "Leyla ile Mecnun", "", 2011, 2013, "Onur Ünlü", "Ali Atay, Ahmet Mümtaz Taylan, Serkan Keskin", 3, "Türkiye", ["Komedi", "Romantik"],
     "Aynı gün aynı hastanede doğan Mecnun ile Leyla'nın absürt, şiirsel ve kahkaha dolu hikâyesi.", 9.1),
    (D, "Ezel", "", 2009, 2011, "Uluç Bayraktar", "Kenan İmirzalıoğlu, Cansu Dere, Haluk Bilginer", 2, "Türkiye", ["Suç", "Dram", "Gerilim"],
     "En yakın dostlarının ve sevdiği kadının ihanetiyle her şeyini kaybeden bir adam, yeni bir yüz ve yeni bir isimle geri döner.", 8.7),
    (D, "Bir Başkadır", "", 2020, 2020, "Berkun Oya", "Öykü Karayel, Fatih Artman, Defne Kayalar", 1, "Türkiye", ["Dram"],
     "Bir temizlik görevlisi ile psikiyatristinin seanslarından yola çıkan, birbirine hiç benzemeyen insanların İstanbul'daki kesişen hayatları.", 8.5),
    (D, "Şahsiyet", "", 2018, 2018, "Onur Saylak", "Haluk Bilginer, Cansu Dere, Metin Akdülger", 1, "Türkiye", ["Suç", "Gerilim", "Gizem"],
     "Alzheimer teşhisi konan emekli bir adliye memuru, unutmadan önce yapması gereken hesaplaşmalara girişir.", 8.9),
    (D, "Masum", "", 2017, 2017, "Seren Yüce", "Haluk Bilginer, Nur Sürer, Ali Atay", 1, "Türkiye", ["Suç", "Dram", "Gizem"],
     "Emekli bir polisin ailesinde yaşanan bir cinayet, herkesin sakladığı sırları tek tek gün yüzüne çıkarır.", 8.6),
    (D, "Muhteşem Yüzyıl", "", 2011, 2014, "Timur Savcı (yapımcı)", "Halit Ergenç, Meryem Uzerli, Nur Fettahoğlu", 4, "Türkiye", ["Tarih", "Dram"],
     "Kanuni Sultan Süleyman döneminde sarayın içindeki güç savaşları, aşklar ve entrikalar.", 7.6),
    (D, "Breaking Bad", "", 2008, 2013, "Vince Gilligan", "Bryan Cranston, Aaron Paul, Anna Gunn", 5, "ABD", ["Suç", "Dram", "Gerilim"],
     "Ölümcül bir teşhis alan kimya öğretmeni, ailesinin geleceğini güvenceye almak için tehlikeli bir işe girişir.", 9.5),
    (D, "Dark", "", 2017, 2020, "Baran bo Odar, Jantje Friese", "Louis Hofmann, Lisa Vicari, Oliver Masucci", 3, "Almanya", ["Bilim Kurgu", "Gizem", "Gerilim"],
     "Küçük bir Alman kasabasında kaybolan çocuklar, dört aileyi nesiller boyu uzanan bir zaman bulmacasının içine çeker.", 9.0),
    (D, "Black Mirror", "", 2011, None, "Charlie Brooker", "Antoloji", 6, "Birleşik Krallık", ["Bilim Kurgu", "Gerilim"],
     "Teknolojinin karanlık yüzüne ayna tutan, her bölümü ayrı bir hikâye anlatan antoloji dizisi.", 8.6),
    (D, "Chernobyl", "", 2019, 2019, "Craig Mazin", "Jared Harris, Stellan Skarsgård, Emily Watson", 1, "ABD, Birleşik Krallık", ["Dram", "Tarih"],
     "1986'daki nükleer felaketin ardından gerçeği arayan ve bedelini ödeyen insanların hikâyesi.", 9.3),
    (D, "Taht Oyunları", "Game of Thrones", 2011, 2019, "David Benioff, D. B. Weiss", "Emilia Clarke, Kit Harington, Peter Dinklage", 8, "ABD", ["Fantastik", "Dram", "Macera"],
     "Yedi Krallık'ın tahtı için soylu aileler savaşırken, kuzeyde çok daha eski bir tehlike uyanmaktadır.", 8.6),
    (D, "Severance", "", 2022, None, "Dan Erickson", "Adam Scott, Britt Lower, John Turturro", 2, "ABD", ["Bilim Kurgu", "Gerilim", "Gizem"],
     "Çalışanların iş ve özel hayat anılarının cerrahi olarak ayrıldığı bir şirkette, bir ekip gerçeği sorgulamaya başlar.", 8.8),
    (D, "The Office", "", 2005, 2013, "Greg Daniels", "Steve Carell, Rainn Wilson, John Krasinski", 9, "ABD", ["Komedi"],
     "Sıradan bir kâğıt şirketinin ofisinde çalışanların gündelik halleri, belgesel kamerasının gözünden.", 8.9),
    (D, "Sherlock", "", 2010, 2017, "Mark Gatiss, Steven Moffat", "Benedict Cumberbatch, Martin Freeman", 4, "Birleşik Krallık", ["Suç", "Gizem"],
     "Ünlü dedektif ve sadık dostu, bu kez günümüz Londra'sında akıl almaz vakaların peşinde.", 8.7),
]

USERS = [
    ("selin", "Selin", "Pazar akşamı film kurdu. Ağlatan dramalar ve iyi bir çay.", "İzmir"),
    ("mert", "Mert", "Bilim kurgu bağımlısı. Nolan hakkında konuşmaya hazırım.", "Ankara"),
    ("zeynep", "Zeynep", "Dizileri tek oturuşta bitirenlerdenim. Polisiye > her şey.", "İstanbul"),
    ("kaan", "Kaan", "Yeşilçam'a gönül vermiş, eski afiş koleksiyoncusu.", "Eskişehir"),
    ("deniz", "Deniz", "Festival takipçisi, yavaş sinema savunucusu.", "Bursa"),
]

REVIEWS = {
    "Babam ve Oğlum": [("Kaçıncı izleyişim bilmiyorum, yine hüngür hüngür. Çetin Tekindor'un her bakışında ayrı bir hikâye var.", False)],
    "Esaretin Bedeli": [("Umut tehlikeli bir şey derler ama bu film tam tersini kanıtlıyor. Her yaşta yeniden izlenmeli.", False)],
    "Yıldızlararası": [
        ("Müzik başladığı an tüylerim diken diken. Bilim kurgunun duygusal tarafını bu kadar iyi yakalayan az film var.", False),
        ("Kitaplık sahnesinde mesajları gönderenin aslında Cooper'ın kendisi olduğunu anladığım an koltuktan kalktım resmen.", True),
    ],
    "Başlangıç": [("Topaç düştü mü düşmedi mi tartışması hâlâ bitmedi bizim evde. Bence asıl mesele Cobb'un artık umursamaması.", True)],
    "Parazit": [("Merdivenler, yağmur, bodrum... Her sahnenin bir sınıf metaforu olduğunu ikinci izleyişte fark ettim.", False)],
    "Breaking Bad": [("'Ben kapıyı çalan adamım' sahnesinden sonra Walter'a bakışım tamamen değişti. Karakter dönüşümünün zirvesi.", True)],
    "Dark": [("Not defteri ve aile ağacı çizmeden izlemeyin. Sonu tam yerine oturdu, nadir görülen bir şey.", False)],
    "Leyla ile Mecnun": [("İsmail Abi'nin her repliği ayrı bir şiir. Türk televizyonunun gördüğü en özgün şey olabilir.", False)],
    "Behzat Ç.: Bir Ankara Polisiyesi": [("Ankara'yı bu kadar gerçek gösteren başka bir yapım yok. Ekip dinamiği muazzam.", False)],
    "Hababam Sınıfı": [("İnek Şaban'ı izlerken gülmekten karnım ağrıdı, Mahmut Hoca'da ise gözlerim doldu. Bir klasik.", False)],
    "Selvi Boylum Al Yazmalım": [("'Sevgi neydi? Sevgi emekti.' Bu cümle için bile izlenir.", False)],
    "Şahsiyet": [("Haluk Bilginer'in hafızası silinirken oyunculuğunun her sahnede güçlenmesi inanılmaz.", False)],
    "Chernobyl": [("Bir belgesel kadar gerçekçi, bir gerilim filmi kadar sürükleyici. Son bölümdeki mahkeme sahnesi efsane.", False)],
    "Kış Uykusu": [("Üç saat diyalog dinledim ve bir saniye sıkılmadım. Ceylan'ın en olgun filmi bence.", False)],
    "Ruhların Kaçışı": [("Yüzsüz'ün trende Chihiro ile oturduğu o sessiz sahne... Animasyonun neler yapabileceğinin kanıtı.", False)],
    "Severance": [("Ofis koridorlarının bu kadar ürkütücü olabileceğini düşünmezdim. Merak duygusu her bölümde artıyor.", False)],
    "Ezel": [("Ramiz Dayı karakteri tek başına bir okul. Diziyi izleyip de 'kardeşim' kelimesine eskisi gibi bakmak zor.", False)],
    "Matrix": [("Kırmızı hapı yutalı 20 yıl oldu, hâlâ etkisindeyim.", False)],
    "Eşkıya": [("Baran'ın İstanbul'da kaybolmuşluğu hâlâ çok güncel. Şener Şen'in en iyi performansı olabilir.", False)],
}

GENERIC = [
    ("Beklentim yüksekti, fazlasıyla karşıladı.", False),
    ("İlk yarısı biraz ağır ama finali her şeye değdi.", False),
    ("Görüntü yönetmenliği tek kelimeyle büyüleyici.", False),
    ("Abartıldığını düşünüyorum, fena değil ama efsane de değil.", False),
    ("Tekrar izlemek isteyeceğim türden.", False),
    ("Arkadaşlarla izlemek için birebir.", False),
]

LISTS = [
    ("mert", "En İyi 10 Bilim Kurgu", "Benim gözümde türün zirvesi. Sıralama tartışmaya açık, yorumlara bekliyorum.", True,
     ["Yıldızlararası", "Matrix", "Dark", "Geliş", "Blade Runner 2049", "Başlangıç", "Severance", "Black Mirror",
      "Dune: Çöl Gezegeni", "Her Şey Her Yerde Aynı Anda"]),
    ("zeynep", "En Sürükleyici 5 Dizi", "Başladığınız anda gece uykusuna veda edin.", True,
     ["Breaking Bad", "Dark", "Şahsiyet", "Ezel", "Behzat Ç.: Bir Ankara Polisiyesi"]),
    ("selin", "Favorilerimmmss", "Karışık ama hepsi kalbimde. Film, dizi fark etmez.", False,
     ["Babam ve Oğlum", "Leyla ile Mecnun", "Ruhların Kaçışı", "Esaretin Bedeli", "The Office", "Selvi Boylum Al Yazmalım"]),
    ("kaan", "Yeşilçam'dan Bugüne Unutulmazlar", "Türk sinemasının farklı dönemlerinden, herkesin bir kez izlemesi gerekenler.", False,
     ["Hababam Sınıfı", "Selvi Boylum Al Yazmalım", "Eşkıya", "Vizontele", "Babam ve Oğlum", "Kış Uykusu"]),
    ("deniz", "Pazar Akşamı Ağlatanlar", "Mendilleri hazırlayın.", False,
     ["Yedinci Koğuştaki Mucize", "Ayla", "Babam ve Oğlum", "Kelebeğin Rüyası", "Esaretin Bedeli"]),
]

FAVORITES = {
    "selin": ["Babam ve Oğlum", "Leyla ile Mecnun", "Ruhların Kaçışı", "The Office"],
    "mert": ["Yıldızlararası", "Matrix", "Dark", "Geliş"],
    "zeynep": ["Breaking Bad", "Şahsiyet", "Behzat Ç.: Bir Ankara Polisiyesi", "Sherlock"],
    "kaan": ["Hababam Sınıfı", "Selvi Boylum Al Yazmalım", "Eşkıya", "Vizontele"],
    "deniz": ["Kış Uykusu", "Bir Zamanlar Anadolu'da", "Parazit", "Mustang"],
}

COMMENTS = [
    "Kesinlikle katılıyorum!",
    "Ben biraz farklı düşünüyorum ama güzel yazmışsın.",
    "Bu yorumu okuyunca tekrar izlemek istedim.",
    "Spoiler uyarısı için teşekkürler, henüz izlemedim 😅",
    "O sahneyi ben de hiç unutamıyorum.",
]


class Command(BaseCommand):
    help = "Geliştirme için örnek veri yükler."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Örnek kullanıcıları silip yeniden oluşturur")

    @transaction.atomic
    def handle(self, *args, reset=False, **options):
        rng = random.Random(42)
        User = get_user_model()
        demo_names = [u[0] for u in USERS]

        if reset:
            User.objects.filter(username__in=demo_names).delete()

        titles = {}
        for kind, name, orig, year, end, director, cast, num, country, genres, overview, _q in TITLES:
            # TMDB adı değiştirmiş olabilir (ör. Taht Oyunları -> Game of Thrones): diğer adlarla da ara
            t = next((c for c in Title.objects.filter(kind=kind, year__in=[year - 1, year, year + 1])
                      if tr_normalize(name) in {tr_normalize(n) for n in [c.name, c.original_name, *c.aka.split("|")]}
                      or (orig and tr_normalize(orig) in {tr_normalize(c.name), tr_normalize(c.original_name)})), None)
            if t:
                titles[name] = t
                continue
            t, _ = Title.objects.get_or_create(
                kind=kind, name=name, year=year,
                defaults=dict(
                    original_name=orig, end_year=end, director=director, cast=cast, country=country,
                    overview=overview,
                    runtime=num if kind == F else None,
                    seasons=num if kind == D else None,
                ),
            )
            t.genres.set([Genre.objects.get_or_create(name=g)[0] for g in genres])
            titles[name] = t

        if User.objects.filter(username__in=demo_names).exists():
            self.stdout.write(self.style.WARNING("Örnek kullanıcılar zaten var; yalnızca yapımlar güncellendi. Sıfırlamak için --reset."))
            return

        users = {}
        for username, display, bio, loc in USERS:
            u = User.objects.create(username=username)
            u.set_unusable_password()  # örnek hesaplar giriş yapamaz, yalnızca içerik sağlar
            u.save()
            u.profile.display_name, u.profile.bio, u.profile.location = display, bio, loc
            u.profile.save()
            users[username] = u

        quality = {row[1]: row[-1] for row in TITLES}
        now = timezone.now()
        all_reviews = []

        for u in users.values():
            watched = rng.sample(list(titles), k=rng.randint(18, 28))
            for name in watched:
                t = titles[name]
                score = round(quality[name] + rng.uniform(-1.6, 1.0))
                score = max(2, min(10, score))
                TitleState.objects.create(user=u, title=t, watched=True, rating=score)

                texts = REVIEWS.get(name, [])
                pick = None
                if texts and rng.random() < 0.7:
                    pick = rng.choice(texts)
                elif rng.random() < 0.15:
                    pick = rng.choice(GENERIC)
                days_ago = rng.randint(0, 120)
                r = Review.objects.create(
                    user=u, title=t, rating=score,
                    watched_on=(now - timedelta(days=days_ago)).date(),
                    text=pick[0] if pick else "", spoiler=pick[1] if pick else False,
                )
                Review.objects.filter(pk=r.pk).update(created_at=now - timedelta(days=days_ago, hours=rng.randint(0, 23)))
                if pick:
                    all_reviews.append(r)

            for name in rng.sample([n for n in titles if n not in watched], k=6):
                WatchlistItem.objects.create(user=u, title=titles[name])

        for username, names in FAVORITES.items():
            for name in names:
                Favorite.objects.create(user=users[username], title=titles[name])

        for username, name, desc, ranked, items in LISTS:
            lst = UserList.objects.create(user=users[username], name=name, description=desc, ranked=ranked)
            for i, n in enumerate(items):
                ListItem.objects.create(list=lst, title=titles[n], position=i)
            for liker in rng.sample([u for k, u in users.items() if k != username], k=rng.randint(1, 4)):
                ListLike.objects.create(user=liker, list=lst)

        for r in all_reviews:
            others = [u for u in users.values() if u != r.user]
            for liker in rng.sample(others, k=rng.randint(0, len(others))):
                ReviewLike.objects.create(user=liker, review=r)
            if rng.random() < 0.35:
                Comment.objects.create(user=rng.choice(others), review=r, text=rng.choice(COMMENTS))

        for a in users.values():
            for b in rng.sample([u for u in users.values() if u != a], k=3):
                Follow.objects.create(follower=a, following=b)

        self.stdout.write(self.style.SUCCESS(
            f"{len(titles)} yapım, {len(users)} örnek kullanıcı, {len(all_reviews)} inceleme ve {len(LISTS)} liste hazır."
        ))
