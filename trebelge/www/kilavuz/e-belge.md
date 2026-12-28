# e-Belge Kılavuzu

Diğer sayfalar: [Ayarlar ve etkileri](/kilavuz/e-belge-ayarlar) · [Alan eşlemeleri](/kilavuz/e-belge-eslemeler)

trebelge, ERPNext belgelerini GİB'in UBL-TR XML'ine çevirir, GİB XSD ve şematron kurallarıyla denetler ve gelen e-belgeleri okur. Entegratörden bağımsızdır ve tek başına hiçbir şey göndermez. Gönderim ya bir entegratör uygulamasıyla (ör. izibiz_erpnext) yapılır ya da **GİB Portal** yöntemiyle: trebelge imzalı paketi hazırlar, siz GİB'in e-Fatura Portalına yüklersiniz. **Doğrudan Entegrasyon** ayrı bir uygulamadır (`dogrudan_erpnext`).

**Menü:** Uygulamalar ekranında **e-Belge**; solda e-Belge ayarları, satış/alış faturaları, irsaliyeler, cariler ve GİB kod listeleri. Entegratör uygulamaları (ör. İzibiz) kendi menülerini e-Belge'nin sol şeridine ekler.

## Kurulum

trebelge, trtaxoffices'i gerektirir (şirket, müşteri ve tedarikçideki vergi dairesi alanı); kurulurken yoksa onu da kurar.

1. `bench --site <site> backup`
2. `bench --site <site> install-app trebelge`
3. `bench restart`

Kurulum GİB kod listelerini (muafiyet, tevkifat, birim, taşıma şekli, ödeme şekli, senaryo, fatura tipi) yükler. Yalnızca alan ekler; standart formların görünümünü değiştirmez.

**e-Belge** kenar çubuğu her trebelge kaydına ulaştırır: Gelen, Giden, Raporlar, ERPNext Belgeleri, Ayarlar, **GİB Kod Listeleri** (iletişim kanalı, taraf kimlik şeması, yanıt kodu ve ad alanları dahil), **UBL Kayıtları** (okunan ve üretilen UBL fatura, irsaliye, irsaliye yanıtı, uygulama yanıtı ve gelen CreditNote kayıtları) ve **UBL Bileşenleri** (adres, taraf, teslimat, sevkiyat, vergi toplamı gibi UBL parçaları; kapalı grup, yalnız inceleme için). UBL kayıtları ve bileşenleri belgeler okunurken ve üretilirken oluşur; elle değiştirilmez.

## Ana veriler

Bir belge ancak bu veriler tamsa GİB kurallarından geçer; eksik olanı **XML Önizle** adıyla söyler.

| Veri | Nerede | Kural |
| --- | --- | --- |
| Şirket adresi | Address (şirkete bağlı, faturada seçili olan; alış iadesinde Billing Address) | İlçe (County) dolu olmalı. Belgede seçili adres yoksa şirketin birincil adresi yazılır; müşteriye ya da tedarikçiye de bağlı adres (doğrudan sevk) ancak şirketin başka adresi yoksa kullanılır |
| Şirket vergi dairesi | Company → Vergi Dairesi | İhracat faturası için zorunlu |
| Müşteri adresi | Faturada seçili müşteri adresi | Her e-faturada zorunlu |
| Teslimat adresi posta kodu | İrsaliyede seçili teslimat adresi → Postal Code | e-İrsaliyede GİB zorunlu |
| Birim kodu | GİB Kod Listeleri → Birim Kodu → ERPNext Kayıtları | Her satır birimi bir koda bağlı: Adet C62, Kg KGM, Metre MTR, Saat HUR, parti/şarj 5B. UOM'daki Common Code artık okunmaz; güncelleme mevcut değerleri bir kez bağlamıştır |
| Vergi numarası | Customer / Supplier → Tax ID | Belgenin alıcısı ve göndericisi için |
| e-Fatura / e-İrsaliye işareti | Customer / Supplier → eFatura kullanıcısı, eIrsaliye kullanıcısı | Senaryoyu belirler; GİB listesinden otomatik dolar |
| Şoför | Driver → Ad Soyad, TCKN / Pasaport No | e-İrsaliyede şoför ya da taşıyıcıdan biri gerekir |
| Taşıyıcı | Supplier, "Is Transporter" işaretli; vergi numarası ve adresi dolu | Şoför yerine kullanılabilir |
| GTİP | Item → Customs Tariff Number | İhracatta 12 hane |

### Kalem vergi şablonları ve GİB kodları

KDV oranı Item Tax Template üzerinde tutulur. **Muafiyet (istisna) kodu faturanın Vergi Kategorisi'nden gelir**: kategori **GİB Kod Listeleri → Muafiyet Kodu → ERPNext Kayıtları**'nda koda bağlanır (ör. 702 → IHRACKAYITLI). Faturanın bütün kalemleri bu kodu taşır; kalem vergi şablonu muafiyet kodunu ve fatura tipini belirlemez. Fatura tipi (SATIS, ISTISNA, IHRACKAYITLI) kategorinin kodundan belirlenir; koda bağlı olmayan kategori SATIS olur. İstisnalı ve vergili kalemler ayrı faturalara yazılır. Tevkifat kodu kalem bazındadır ve şablona bağlanır (**Tevkifat Kodu → ERPNext Kayıtları**); tevkifatlı kalem varsa tip TEVKIFAT, iadede IADE olur. (Güncelleme, eskiden şablona bağlı muafiyet kodlarını şablonların kategorisine taşır; taşınamayanları **e-Belge Kurulum Kontrolü** raporu gösterir.)

- **İstisna kodu**: istisna ya da özel durum kodu. Örnekler: 701 ihraç kayıtlı satış, 702 DİİB / geçici kabul kapsamında ihraç kayıtlı, 301 mal ihracatı, 351 istisna olmayan diğer. **GİB Kod Listeleri → Muafiyet Kodu** her kodun ilgili olduğu vergiyi (KDV, ÖTV, Konaklama Vergisi), GİB grubunu, kullanılabileceği fatura tiplerini, gerektirdiği senaryoyu ve trebelge'nin onu üretip üretemediğini gösterir.
- **Tevkifat kodu**: tevkifat kodu ve oranı, ör. 603-70. Şablonda KDV satırının yanında, tevkif edilen kısmı eksi oranla geri alan bir satır bulunur (ör. +20 ve -14).
- **GİB Vergi Kodu** (şablonun Vergiler tablosunda her satır): o hesabın GİB vergi kodu. Gönderilen faturada vergi satırı, hesabının kalemlerin şablonlarındaki koduyla yazılır: ÖTV (0071, 0073-0077, 9077) ve Konaklama Vergisi (0059) için kod girilmelidir; kodsuz hesap KDV (0015) sayılır. Tevkifat kodu (ör. 624) burada vergi tipi sayılmaz. Bir hesaba iki şablonda farklı kod verilmişse fatura gönderilmez.
- **Yön (satış / alış)**: GİB kodları satışta ve alışta aynıdır; şablonun hangi taraf için olduğunu ERPNext'in standart bağı söyler: Kalem (ya da Kalem Grubu) → **Vergi** tablosunda her satır bir şablonu bir **Vergi Kategorisi**ne bağlar, belgenin vergi kategorisi şablonu seçer. Her vergi kategorisinde **e-Belge Yönü** seçilir: **Satış** ya da **Alış**. İade kategorisi belgesinin tarafındadır: satış iadesi kategorisi Satış, alış iadesi kategorisi Alış (belgenin iade olup olmadığı belgenin kendisindedir). Yalnız Alış kategorilerinde bağlı şablon alış şablonudur. Eski **GİB Alış Şablonu** işareti kaldırıldı: güncellemeden sonra, işaretli şablonlardan başka şablon bağlanmamış ve yönü boş kategoriler Alış yapılır (kategoriye not düşülür); diğer işaretli şablonlara, yönü sizin seçmeniz için not düşülür.
- **ÖTV**: ÖTV kendi vergi satırıdır (net toplam üzerinden ya da tutar). KDV'nin matrahına ÖTV dahilse KDV satırı ERPNext'te **önceki satır toplamı üzerinden** (On Previous Row Total, ÖTV satırını gösteren) girilir; e-Belgede KDV matrahı net tutar + ÖTV olur. ÖTV istisna kodlarında (101-108; istisna değilse 151) kod Vergi Kategorisi'ne bağlanır, şablonda %0 ÖTV satırı olur; fatura ISTISNA olur. 703 / 704 (ÖTV'li ihraç kayıtlı) ihraç kayıtlı şablon gibi KDV ve ÖTV'yi eksi oranla geri alır.
- **Konaklama Vergisi** (0059): faturada bu kodlu bir vergi satırı tutar taşıyorsa fatura tipi KONAKLAMAVERGISI olur. Diplomatik istisnada (001) şablonda %0 Konaklama Vergisi satırı olur; fatura ISTISNA olur.
- **Özel matrah** (801-812): şablon koda bağlanır, KDV oranı %0'dır (KDV fiyata dahildir) ve şablonda **Özel Matrah KDV Oranı** girilir. Satırda **Özel Matrah** tutarı girilir; e-Belgeye KDV bu matrah üzerinden yazılır, ödenecek tutara eklenmez. Fatura tipi OZELMATRAH olur.
- İhraç kayıtlı şablon KDV'yi hesaplar ve tecil hesabına eksi oranla geri alır (+20 / -20); e-faturada KDV kod 701 ile görünür, ödenecek tutar KDV'siz olur.
- Bir faturadaki tüm kalemler aynı tür kod taşımalıdır; bir fatura tek tipte olur.

İhracat faturasında ayrıca faturada Teslim Şekli (Incoterm) ve GİB Taşıma Şekli seçilir. 702 kodlu satırda **DİİB**, **DİİB Satırı** ve kalemin GTİP'i gerekir. Satırın **DİİB** alanında müşterinin onaylanmış Dahilde İşleme İzin Belgesi seçilir: belgeler **e-Belge → Dahilde İşleme İzin Belgesi** listesinde ya da müşterinin Bağlantılar bölümünde (Dahilde İşleme) tutulur; şirketin kendi DİİB'leri Şirket kaydında. Sonra **DİİB Satırı** alanında o DİİB'in **Satırlar** tablosundaki satırlardan biri seçilir; satırın **DİİB Satır Kodu** (11 karakter, noktasız: DİİB'deki 12.3.45678.901 → 12345678901) ve **DİİB Tanım**ı oradan gelir ve satırda değiştirilemez. DİİB satırları ürünlere bağlı değildir; yalnız o DİİB için geçerlidir. Kodu eksik satırı olan 702'li fatura onaylanamaz (Submit); ikisi eksikse GİB faturayı reddettiği için fatura gönderilmez. Alanlar teklif, sipariş, irsaliye ve faturada aynıdır, siparişten faturaya taşınır.

**Belgeden belgeye teslim (702, kendi DİİB'imizle):** malı kendi DİİB'imiz kapsamında ürettiysek satırda müşterinin DİİB'inden sonra **Satıcı DİİB'i** (şirketimizin DİİB'i) ve **Satıcı DİİB Satırı** da seçilir. e-Faturaya satırda **Satıcı Satır Kodu** (SATICIDIBSATIRKOD), faturada **Karşı Belge No** (KARSIBELGENO: müşterinin DİİB'inin numarası ve tarihi) kendiliğinden yazılır; Karşı Belge No ayrıca girilmez. Satıcı DİİB'i seçilmeyen faturada ikisi de yazılmaz. GİB bu bilgileri zorunlu tutmaz: Satıcı DİİB'i seçilip satırı seçilmezse kaydederken uyarı çıkar, gönderim durmaz.

### GİB kod listeleri

Seçenekleri sabit olan alanların değerleri **e-Belge → GİB Kod Listeleri**ndedir. İlk liste uygulamayla gelir; adları değiştirebilir, yeni kod ekleyebilirsiniz. Güncellemeler yalnız eksik kodları ekler ve boş adları doldurur; silinen hazır kod bir sonraki güncellemede geri gelir.

Her kodun iki işareti vardır:
- **Devre Dışı** sizindir. Kullanmadığınız kodu silmek yerine işaretleyin; güncellemeler bu işarete dokunmaz.
- **Standart Dışı** bizimdir ve salt okunurdur. GİB bir kodu listeden çıkardığında trebelge güncellemesi işaretler; GİB kodu geri alırsa işaret kalkar.

İki işaretten biri olan kod formlarda seçilemez ve giden belgede kullanılamaz ("… kodu devre dışı veya standart dışı, belge üretilmedi"). Gelen belgelerde böyle bir kod okunur, yalnız kayda geçer.

**ERPNext kayıtlarını bağlama.** ERPNext'in kendi kayıtları değişmez; hangi kaydın hangi koda karşılık geldiğini kod listesinde siz belirlersiniz:
- **Birim**, **Ödeme Şekli**, **İstisna** ve **Tevkifat** kodlarında **ERPNext Kayıtları** tablosu vardır. Bir koda birden çok kayıt bağlanabilir (örneğin "Adet" ve "Nos" birimleri → C62). Bir kayıt aynı listede yalnız bir koda bağlanır. Gelen belgede kod okunurken **Varsayılan** işaretli kayıt kullanılır.
- **Para Birimi** ve **Ülke** kodları tek bir ERPNext kaydına bağlanır. Belgede para biriminin ve adres ülkesinin bağlı olduğu kod yazılır. Bağı boş olan koda her güncellemede aynı kodlu ERPNext kaydı bağlanır (TRY → TRY, TR → Türkiye); sizin bağlarınız değişmez. Bir ERPNext ülkesi birden çok koda bağlıysa belge üretilmez; birini bırakın.

## e-Belge serileri

**TR GIB eBelge Company Settings → Seriler** (şirket başına): her belge türü (e-Fatura, e-Arşiv, e-İrsaliye, İrsaliye Yanıtı, Uygulama Yanıtı) için bir ya da daha çok seri tanımlanır. **Uygulama Yanıtı** serisi, ticari faturaya verilen KABUL / RED yanıtlarının numarasıdır; entegratörü trebelge'nin oluşturduğu yanıtı gönderebilen şirketlerde gerekir (aşağıda, Gelen belgeler → Giden yanıtlar):

| Alan | Ne girilir |
| --- | --- |
| Seri Öneki | 3 karakter (büyük harf/rakam); her önek yalnız bir seride. e-Fatura ve e-Arşiv ayrı seri kullanmalıdır |
| Başlangıç Sayacı | Serinin ilk sıra numarası; entegratör portalındaki sayaçla aynı. Numarayı entegratör verir; bu sayacın altında bir numara gelirse belgeye uyarı düşülür. GİB Portal yönteminde numarayı trebelge verir (aşağıda) |
| Şablon (XSLT) | Serinin görsel şablonu (en fazla 1 MB, görseller 60 KB); boşsa GİB'in standart şablonu |
| Varsayılan | Her türde bir seri; ilk satır kendiliğinden varsayılan olur |

Satış faturası, alış iadesi ve irsaliyedeki **e-Belge Serisi** alanı boşsa belgenin türünün (müşteri e-Fatura kullanıcısıysa e-Fatura, değilse e-Arşiv; irsaliyede e-İrsaliye) varsayılan serisi kullanılır; yalnız o türlerin serileri seçilebilir, belge gönderilene kadar değiştirilebilir. Seri başka belgeye kopyalanmaz: irsaliyeden kalem alınan fatura kendi serisini korur, yeni belge (iade dahil) türünün varsayılan serisini alır.

**e-Belge → PDF Önizle** (irsaliyede **e-İrsaliye → PDF Önizle**): belge, gönderilecek XML'iyle ve serisinin şablonuyla PDF olarak açılır. Hiçbir şey kaydedilmez ya da gönderilmez; numara serinin öneki, yıl ve başlangıç sayacıdır; sayfanın üstünde ortalı olarak şirketin e-Belge ayarlarındaki **Taslak Afiş Mesajı** yazar (varsayılan "ÖNİZLEME"; boşsa yazı çıkmaz).

## Satıcı bilgileri

Şirket (Company) kartındaki **MERSİS No** (16 hane), **Ticaret Sicil No** ve **Website**, şirketin e-Fatura, e-Arşiv ve e-İrsaliyelerinde yer alır; boş bırakılan yazılmaz.

## Ödeme bilgisi ve IBAN

Faturanın ödeme planındaki her **Mode of Payment** için e-Fatura / e-Arşiv'e ödeme şekli ve IBAN yazılır. Ödeme şeklinin kodu **GİB Kod Listeleri → Ödeme Şekli → ERPNext Kayıtları**'nda bağlanır (ör. 42 → Havale/EFT); hiçbir koda bağlı olmayan ödeme şekli yazılmaz. (Mode of Payment'taki eski **GİB Ödeme Şekli** alanı kaldırıldı; değerleri güncellemede bu tabloya aktarıldı.) iade faturalarında ödeme bilgisi olmaz. GİB'in standart görseli IBAN'ı yalnız 42 (banka hesabına ödeme) kodunda gösterir.

IBAN, türü (Type) **Bank** olan ödeme şekillerinde yazılır ve şirketin **Bank Account** kayıtlarından, şu sırayla ilk bulunandan gelir (devre dışı ya da IBAN'ı boş hesaplar atlanır):

1. Faturanın **e-Belge Bilgileri** bölümündeki **Ödeme Banka Hesabı**
2. Müşteri kartındaki **Company Bank Account**
3. Mode of Payment'ta şirket için seçili hesaba bağlı Bank Account
4. Şirketin **Is Default** işaretli Bank Account'u: e-Belgenin varsayılan ödeme IBAN'ı. Bağlı muhasebe hesabının (Account) para birimi biliniyor ve şirketin para biriminden farklıysa kullanılmaz; para birimi bilinmiyorsa kullanılır.

### Banka listesi

Şirket faturada birden çok hesabını göstermek isterse hesapları **Bank Account → e-Belge Banka Listesinde** ile seçer (menüde **e-Belge → Ayarlar → Şirket Banka Hesapları**). En az bir hesap seçilmişse, Bank türündeki ödeme şekli seçili hesapların her biri için ayrı yazılır:

- şirketin para birimindeki hesaplar her faturada;
- faturanın para birimi ya da fiyat listesinin para birimi şirketinkinden farklıysa o para birimindeki hesaplar da;
- sıra: önce şirketin para birimi, sonra faturanınki, sonra fiyat listesininki; aynı para biriminde önce müşteri kartındaki **Company Bank Account** (listeye seçilmemiş olsa da), sonra **Is Default** hesap, sonra ada göre. Müşterinin hesabı, para birimi bu faturanın para birimlerinden biri değilse yazılmaz.

Hesabın para birimi bağlı olduğu muhasebe hesabının (**Account**) para birimidir; muhasebe hesabı ya da IBAN'ı olmayan hesap listeye girmez (kaydederken uyarılır). Her hesapla banka adı (**Bank**) ve şube (**Branch Code**) de yazılır. Müşterinin fatura adresi şirketin ülkesinden başka bir ülkedeyse her hesaba bankanın **SWIFT** kodu (Bank → SWIFT Number) hesap açıklaması olarak eklenir; döviz hesabının bankasında SWIFT yoksa hesap kaydedilirken uyarılır.

Faturada **Ödeme Banka Hesabı** seçilmişse yalnız o hesap yazılır. Hiç hesap seçmemiş şirketlerde yukarıdaki sırayla tek hesap yazılmaya devam eder. Tek hesap yazıldığında da kural aynıdır: müşterinin fatura adresi başka bir ülkedeyse hesaba bankasının SWIFT kodu eklenir. Görselin listeyi nasıl gösterdiği şablona bağlıdır: GİB'in standart görseli yalnız ilk IBAN'ı gösterir; şirketin kendi şablonu bütün listeyi gösterebilir.

Kodlar **GİB Kod Listeleri → Ödeme Şekli** listesindedir; ilk liste uygulamayla gelir, adları değiştirebilir, yeni kod ekleyebilirsiniz; güncellemeler bunları korur.

## XML Önizle

Onaylanmış satış faturasında **e-Belge → XML Önizle**, irsaliyede de aynı düğme: belgenin GİB XML'ini oluşturur, XSD ve şematronla denetler, hiçbir şey kaydetmez. "GİB XSD ve şematron doğrulamasından geçti" yazıyorsa belge gönderilebilir; yazmıyorsa eksik veri adıyla listelenir. Önizlemede numara yoktur, yerinde **-** yazar (PDF önizlemede de); numarayı belge gönderilince entegratör verir.

### Alanlar nerede

e-Belge alanlarının hepsi belgenin **e-Belge** sekmesindedir. Sekme taslakta da görünür:

- Üstte e-Belgenin sonucu: durumu, numarası, ETTN'si ve notları.
- Altında onaydan önce doldurulan alanlar: **e-Belge Bilgileri** bölümü (Stok Hareketi'nde **Taşıma (e-İrsaliye)**); senaryo, fatura tipi, seri, posta kutusu, GİB taşıma şekli, **e-Belge Gönderimine Kapalı** vb.

Müşteri, tedarikçi, ürün, şirket gibi kartlarda da e-Belge alanları **e-Belge** sekmesindedir. Belge satırlarında sekme, satır açılınca görünür.

### Onaylarken GİB denetimi

Satış faturası, alış iadesi, irsaliye ve e-İrsaliye olarak gidecek Stok Hareketi onaylanırken e-Belgesinin XML'i oluşturulur ve GİB'in XSD ve şematron kurallarıyla denetlenir. Hata varsa ya da XML eksik veri ya da bir program hatası yüzünden oluşturulamıyorsa (ör. adreste ilçe yok; program hatasının ayrıntısı Error Log'dadır) belge **onaylanmaz**: neden gösterilir (şematron hatasında GİB'in kendi mesajı), belge taslak kalır, muhasebe ve stok kaydı oluşmaz. Hatayı düzeltip yeniden onaylayın.

- Denetim, şirketin o belge türünü trebelge ile gönderdiği durumda yapılır.
- Satış iadesinde iade edilen faturanın e-belge numarası da aranır: numarası yoksa ya da **İade Edilen Fatura** boşsa iade onaylanmaz.
- Stok Hareketi, **Şoför** ya da **Araç Plakası** girilmişse denetlenir (bu alanlar yalnız e-İrsaliye içindir).
- Denetlenmeyenler: **e-Belge Gönderimine Kapalı** belgeler, açılış faturaları, müşterinin kestiği (gelen e-Belgesi bağlı) iadeler ve iade irsaliyeleri.

### Senaryo nasıl seçilir

Senaryo GİB'in senaryo listesinden (**GİB Kod Listeleri → Senaryo (ProfileID)**) seçilir. Listede her senaryonun hangi belge için olduğu, iade faturasına izin verip vermediği, hangi fatura tipleriyle kullanılabildiği ve trebelge'nin onu henüz üretip üretemediği (**trebelge Üretebilir**) yazar. Bu alanları her güncelleme GİB'in kurallarından doldurur; kullanıcı değiştirmez.

| Durum | Senaryo |
| --- | --- |
| Müşteri e-Fatura kullanıcısı | Faturadaki **e-Fatura Senaryosu** (ör. TICARIFATURA, TEMELFATURA, IHRACAT) |
| İade faturası | Seçilen senaryo GİB'e göre iadeye izin veriyorsa o (TEMELFATURA, KAMU, …), vermiyorsa TEMELFATURA |
| Müşteri e-Fatura kullanıcısı değil | EARSIVFATURA; IHRACAT ve YOLCUBERABERFATURA hariç (bunlar Ticaret Bakanlığı'na gider, alıcının e-Fatura kullanıcısı olması gerekmez) |
| Kalemde mal ihracatı kodu (301) | Senaryo boşsa IHRACAT önerilir; değiştirilebilir. 301 başka senaryoda ISTISNA tipi faturadır; kaydederken uyarılır |
| Faturada Yatırım Teşvik Belge No var | Senaryo boşsa YATIRIMTESVIK; müşteri e-Fatura kullanıcısı değilse EARSIVFATURA ve YTB fatura tipleri (YTBSATIS, YTBISTISNA, …) |
| Faturada ya da müşteride HKS seçili (Hal Kayıt Sistemi) | HKS; müşteri e-Fatura kullanıcısı değilse EARSIVFATURA ve HKSSATIS tipi |
| Faturada ya da müşteride ILAC_TIBBICIHAZ ya da IDIS seçili | O senaryo (yalnız e-Fatura'da vardır); müşteri e-Fatura kullanıcısı değilse olağan EARSIVFATURA |
| **e-Belge Fatura Tipi** SARJ / SARJANLIK | Senaryo boşsa ENERJI; müşteri e-Fatura kullanıcısı değilse EARSIVFATURA aynı tiple |
| **e-Belge Fatura Tipi** TEKNOLOJIDESTEK | EARSIVFATURA (GİB bu tipi yalnız e-Arşiv'de kabul eder) |
| Müşteri SGK (VKN 7750409379) | Senaryo faturada, müşteride ya da grupta seçilmemişse TEMELFATURA (SGK'nın kılavuzu); fatura tipi SGK (tevkifatlıysa TEVKIFAT) |
| Kalemde yolcu beraberi eşya kodu (501) | Senaryo boşsa YOLCUBERABERFATURA önerilir; değiştirilebilir. Başka senaryoda kaydederken uyarılır |
| İrsaliye | İrsaliyedeki **e-İrsaliye Senaryosu**, boşsa serinin senaryosu, o da boşsa TEMELIRSALIYE |

Faturadaki **e-Fatura Senaryosu** (**e-Belge Bilgileri** bölümü) şu sırayla ilk dolu olandan gelir, faturada değiştirilebilir:

1. Kalemlerden birinde mal ihracatı kodu (301) varsa IHRACAT, yolcu beraberi eşya kodu (501) varsa YOLCUBERABERFATURA, faturada Yatırım Teşvik Belge No varsa YATIRIMTESVIK, e-Belge Fatura Tipi SARJ / SARJANLIK ise ENERJI, TEKNOLOJIDESTEK ise EARSIVFATURA
2. Müşteri → e-Belge → **e-Fatura Senaryosu**
3. Müşteri grubu → hesaplar tablosunda şirketin satırı → **e-Fatura Senaryosu** (hesap boş kalabilir)
4. Alıcının kılavuzunun istediği senaryo (SGK: TEMELFATURA; GİB Kod Listeleri → Fatura Tipi → Alıcının Senaryosu)
5. TR GIB eBelge Company Settings → Seriler → **Senaryo**
6. Hiçbiri seçili değilse TICARIFATURA

Senaryo seçim kutuları yalnız o belge türünün senaryolarını gösterir. trebelge'nin henüz üretemediği bir senaryo (ör. OZELFATURA) seçilebilir ama belge gönderilemez; kaydederken uyarılır.

**Matbudan e-İrsaliye:** önce kâğıda basılmış (matbu) bir irsaliye için e-İrsaliye düzenlenecekse irsaliyede **e-İrsaliye Tipi**ni MATBUDAN seçin, **Matbu İrsaliye No** ve **Matbu İrsaliye Tarihi**ni girin. Bunlar e-İrsaliyeye matbu belge bilgisi olarak yazılır.

### Kaydederken uyarılar

Satış faturası, satış siparişi, irsaliye ve Stok Hareketi kaydedilirken e-Belgeyi sonradan durduracak durumlar turuncu bir **e-Belge Uyarısı** ile hemen söylenir; kayıt engellenmez:

- senaryo bu belge türüne ait değil, iadeye izin vermiyor ya da trebelge henüz üretemiyor;
- kalemlerin muafiyet kodları farklı fatura tipleri istiyor, ya da kodu trebelge henüz üretemiyor (ör. 555);
- bir muafiyet kodu bu fatura tipinde ya da senaryoda kullanılamıyor (ör. 701 yalnız IHRACKAYITLI);
- kalemde mal ihracatı kodu (301) var ama senaryo IHRACAT değil;
- özel matrahlı kalemde Özel Matrah tutarı ya da şablonun Özel Matrah KDV Oranı eksik;
- şarj faturasında (SARJ, SARJANLIK) araç plakası, şarj başlangıcı / bitişi, ESU raporu ya da şarj ünitesi seri no eksik; Teknoloji Destek faturasında alıcı TCKN'li kişi değil ya da kalemin cihaz türü / IMEI'si eksik;
- HKS faturasında ya da HKSIRSALIYE'de bir satırın HKS Künye No'su 19 karakter değil;
- IDIS faturasında ya da IDISIRSALIYE'de IDIS Sevkiyat No ya da bir satırın IDIS Etiket No'su eksik ya da biçimi yanlış;
- ILAC_TIBBICIHAZ faturasında takip edilen bir ürünün satırı için takip uygulaması (tıbbi cihazda trsbuts) kimlik veremiyor;
- satış belgesinin vergi kategorisi Alış yönlü, ya da kalemde yalnız Alış kategorilerinde bağlı bir vergi şablonu kullanılmış;
- yatırım teşvik faturasında belge no / tarihi, kalemin harcama tipi, makine bilgileri ya da şablonun vazgeçilen KDV oranı eksik;
- KAMU faturasında IBAN ya da ödemeyi yapacak birimin 10 haneli VKN'si yok; SGK'ya giden faturada SGK'nın istediği alanlar eksik;
- kalemde yolcu beraberi eşya kodu (501) var ama senaryo YOLCUBERABERFATURA değil, ya da YOLCUBERABERFATURA'da yolcunun bilgileri, aracı kurum veya 501 kodu eksik;
- 702 kodlu (DİİB'li ihraç kayıtlı) satırda GTİP ya da 11 karakterlik DİİB Satır Kodu eksik (satırda DİİB Satırı seçilmemiş), ya da satırda müşterinin DİİB'i seçilmemiş (DİİB seçilmemesi gönderimi durdurmaz; GİB yalnız satır kodunu ve GTİP'i ister; satır kodu eksikse fatura onaylanamaz);
- e-İrsaliye olarak gidecek irsaliyede ve Stok Hareketinde teslimat adresinin posta kodu GİB'in istediği biçimde değil (81 il koduyla başlayan 5 hane; yurt dışı adreste de aranır);
- araç ya da dorse plakası Türk plakası biçiminde değil: yabancı plaka olarak yazılır, yanlış yazılmış bir Türk plakasını GİB ayırt edemez;
- kalemin tevkifat kodu GİB'in kod listesinde yok (650: GİB oranını listeler ama kodu reddeder);
- matbudan e-İrsaliyede matbu irsaliyenin numarası ya da tarihi eksik;
- fatura tarihi, aynı seriden o yıl gönderilen son e-Belgenin tarihinden eski: entegratör kabul etmeyebilir; tarih yalnız fatura onaylanmadan değiştirilebilir (bu uyarı alış iadesi kaydedilirken de verilir);
- irsaliyenin müşterisi e-İrsaliye kullanıcısı değil: e-İrsaliye müşteriye iletilmez (e-postalanacağı adres ya da adresin olmadığı yazılır);
- **kurulum**: istisna koduna bağlı Vergi Kategorisi'nin e-Belge Yönü girilmemiş; satırdaki şablon, ERPNext'in o kategori için kaleme verdiği şablon değil (elle seçilmiş ya da kalemin Item Tax tablosunda bu kategoriyle şablon yok); şablon kodunun istediği biçimde değil: ihraç kayıtlı kodda (701–704) KDV oranı ve aynı oranın eksisi iki satır yok, KDV hesaplanmayan kodda (ör. 301) KDV oranı 0 değil, vazgeçilen KDV'li kodda (308, 339) Vazgeçilen KDV Oranı boş, ya da şablonun satırlarında GİB Vergi Kodu yok.

Aynı denetimler belge entegratöre gönderilirken yeniden yapılır; orada GİB'in kabul etmeyeceği belge gönderilmez. **Entegratöre Gönder** onayında bu uyarılar listelenir; uyarılara rağmen gönderirseniz uyarılar, gönderenin adıyla belgeye ve gönderim kaydına not edilir.

**e-Belge Kurulum Kontrolü** raporu (e-Belge → Raporlar) bütün kurulumu bir kerede gösterir: Alış Vergi Kategorisi girilmemiş şirketler, e-Belge Yönü girilmemiş ama kalemlerde kullanılan vergi kategorileri, koduna uymayan şablonlar, satırlarında GİB Vergi Kodu olmayan tevkifat şablonları ve bir koda bağlı olduğu hâlde hiçbir kalemin Item Tax tablosunda olmayan şablonlar. İlk belgeyi göndermeden önce bu raporun boş olması beklenir.

 Belge gönderilince posta kutusu, seri ve senaryo kilitlenir; gönderim hata alırsa ya da iptal edilirse yeniden açılır.

### Özel durumlar

- **İade**: ERPNext'in iade (Return) faturası IADE tipinde yazılır; iade edilen faturanın e-belge numarası gerekir. Tevkifatlı (GİB tevkifat koduna bağlı şablonlu) faturanın iadesi TEVKIFATIADE olur, alış iadesinde olduğu gibi: her satırda asıl KDV oranı, ama yalnız tahsil edilen KDV (KDV − tevkif edilen) yazılır, tevkifat ayrıca gösterilmez; ödenecek tutar net + tahsil edilen KDV'dir. Yatırım teşvikli faturada e-Arşiv'de tipi YTBTEVKIFATIADE olur. SGK'ya iade faturası gönderilemez.
- **İhraç kayıtlı (701–704)**: KDV (703 / 704'te ÖTV de) hesaplanır ama tahsil edilmez; e-faturada vergi kodla görünür, ödenecek tutar vergisizdir. 703 / 704 şablonunda ÖTV de KDV gibi iki satırla (oran ve eksisi, tecil hesabına) girilir; satırlara GİB Vergi Kodu (ÖTV 0071 vb., KDV 0015) yazılır. **İadesi**: ihraç kayıtlı satışın iadesi (Sales Invoice → Return) IADE tipiyle gönderilir; satırlar aynı kodu taşır, KDV yine görünür ama ödenecek tutara girmez, iade edilen faturaya atıf (BillingReference) yazılır. İadenin kendi Vergi Kategorisi koda bağlı değilse ve KDV geri alınıyorsa kod, iade edilen faturanın kategorisinden gelir. İade faturasında başka muafiyet kodlu satır varsa trebelge onu henüz gönderemez.
- **İhracat (301)**: Incoterm, GİB taşıma şekli, şirket vergi dairesi ve 12 haneli GTİP gerekir. Fatura Ticaret Bakanlığı'na (GTB) gider; GTB gümrük çıkışı tamamlanınca kabul, aksi halde ret uygulama yanıtı döner. e-Belge durumu sorgulandığında kabuldeki GTB Referans No, GÇB Tescil No ve Fiili İhracat Tarihi gönderim kaydının **İhracat (Gümrük)** bölümüne, GÇB Tescil No ile Fiili İhracat Tarihi satış faturasının e-Belge sekmesine (salt okunur) yazılır; retteki gerekçe kaydın durum açıklamasına yazılır. GTB'nin yanıtı için süre yoktur; durum sorgulanmaya devam eder.
- **Yatırım teşvik (YTB)**: müşterinin **Yatırım Teşvik Belge No / Tarihi** (Müşteri → e-Belge) sipariş ve faturaya kendiliğinden gelir; faturada değiştirilebilir. Belge no doluysa fatura yatırım teşvik kapsamındadır: e-Fatura'da YATIRIMTESVIK senaryosu (SATIS, ISTISNA, IADE, TEVKIFAT), e-Arşiv'de YTBSATIS, YTBISTISNA, YTBIADE, YTBTEVKIFAT tipleri. GİB'in kılavuzu ve kuralları:
  - belge numarası 6 hanedir, tarihiyle birlikte e-Belgeye yazılır;
  - her kalemin **YTB Harcama Tipi** olur (Kalem → Yatırım Teşvik Harcama Tipi'nden gelir, faturada değiştirilebilir): 01 makine ve teçhizat, yazılım, gayrimaddi hak; 02 inşaat işleri; 03 arsa / arazi; 04 diğer;
  - 01'de **YTB Makine ID** ve **Makine Teçhizat Sıra No** girilir (Makine Adı boşsa kalemin adı);
  - iade dışında her kalemde KDV olur. KDV alınmayacaksa (istisna): faturanın Vergi Kategorisi 01 kalemleri için **308**, 02 kalemleri için **339** koduna bağlı olur (ikisi ayrı fatura) ve kalemler KDV oranı %0 olan bir kalem vergi şablonuyla yazılır; fatura ISTISNA (e-Arşiv'de YTBISTISNA) olur. Şablonda **Vazgeçilen KDV Oranı** (ör. 20) girilir: e-Belgeye vazgeçilen KDV bu oranla, fatura tutarına eklenmeden yazılır. 03 ve 04 istisna olamaz.
- **Hal Kayıt Sistemi (HKS, HKSIRSALIYE)**: hal kayıt sistemine bildirilen malın satışında faturanın ya da müşterinin **e-Fatura Senaryosu** HKS, irsaliyenin **e-İrsaliye Senaryosu** HKSIRSALIYE seçilir. e-Fatura'da senaryo HKS, tip her zamanki gibi (SATIS, …); müşteri e-Fatura kullanıcısı değilse e-Arşiv'de HKSSATIS tipi olur. GİB'in kuralına göre her satırda malın 19 karakterli künye numarası bulunur: satırın **HKS Künye No**'su (irsaliyeden faturaya kendiliğinden geçer); e-Belgeye ek kalem kimliği KUNYENO olarak yazılır. Komisyoncu faturası (KOMISYONCU, e-Arşiv'de HKSKOMISYONCU) henüz gönderilemez: GİB'in komisyon, navlun, rüsum, stopaj gibi kesinti satırları için kılavuzu yoktur. GİB şematron kuralları HKSInvioceCheck, DespatchAdviceHKSKunyeCheck ve HKS-Ornek1.xml örneği.
- **İlaç ve tıbbi cihaz (ILAC_TIBBICIHAZ)**: Bu senaryo yalnızca ürün kimliklerini veren bir uygulama kuruluysa kullanılabilir; tıbbi cihazlar (ÜTS) için bu uygulama **trsbuts**'tır. Faturanın ya da müşterinin **e-Fatura Senaryosu** ILAC_TIBBICIHAZ seçilir (tipler SATIS, ISTISNA, TEVKIFAT, TEVKIFATIADE, IADE, IHRACKAYITLI; iade faturası da bu senaryoda gider). Ürünün ÜTS bilgileri ve satırın kimlikleri trsbuts'un alanlarındadır; trebelge bunları e-Faturaya yazar. Takip edilmeyen satırlar GİB'in istediği gibi DIGER 1111111111 ile yazılır. GİB İlaç ve Tıbbi Cihaz Teslimlerine İlişkin Fatura Teknik Kılavuzu v1.2.
- **İnşaat demiri (IDIS, IDISIRSALIYE)**: İnşaat Demiri İzleme Sistemi'ne bildirilen teslimlerde faturanın ya da müşterinin senaryosu IDIS, irsaliyenin **e-İrsaliye Senaryosu** IDISIRSALIYE seçilir. Belgeye IDIS'in verdiği **IDIS Sevkiyat No** (SE-0000000 ya da ES-0000000; satıcının SEVKIYATNO kimliği olarak yazılır), her satıra en az bir **IDIS Etiket No** (2 harf ve 7 rakam, her satıra bir tane; ETIKETNO olarak yazılır) girilir. İkisi de irsaliyeden faturaya kendiliğinden geçer. GİB İDİS Kapsamında Yapılan Teslimlere İlişkin Fatura ve İrsaliye Teknik Kılavuzu v1.0.
- **Elektrikli araç şarjı (SARJ, SARJANLIK)**: faturanın **e-Belge Fatura Tipi** seçilir; e-Fatura'da senaryo ENERJI olur, e-Arşiv'de tip aynı kalır. **Elektrikli Araç Şarjı** bölümünde **Araç Plakası** (alıcının PLAKA kimliği olarak yazılır), **Şarj Başlangıcı / Bitişi** (tarih ve saatle fatura dönemi) girilir; SARJ'da **ESU Rapor ID** (GUID) ve **ESU Rapor Tarihi**, SARJANLIK'ta her kaleme yazılan **Şarj Ünitesi Seri No**. GİB şematron kuralları 177, 289, 382, 386, 509 ve SARJ.xml / SARJANLIK.xml örnekleri.
- **Teknoloji Destek (TEKNOLOJIDESTEK)**: faturanın **e-Belge Fatura Tipi** seçilir; yalnız e-Arşiv'de gönderilir. Alıcı TCKN'li bir kişidir. Her kalemin **Teknoloji Destek Cihazı** (Kalem'den gelir: TELEFON ya da TABLET_PC) ve **Cihaz IMEI / Seri No**'su olur (boşsa satırın tek seri numarası); e-Belgeye ek kalem kimliği olarak yazılır.
- **KAMU** (kamu idareleri): müşterinin ya da faturanın senaryosu KAMU seçilir. GİB'in kuralına göre faturada geçerli bir Türkiye IBAN'ı olmalıdır: ödeme planında banka ödeme şekli varsa onun IBAN'ı, yoksa ödeme şekli 42 (banka hesabına ödeme) ile faturanın **Ödeme Banka Hesabı**, müşterinin Company Bank Account'u ya da şirketin para birimindeki varsayılan banka hesabı yazılır. Kamu e-Fatura Kılavuzu'nun "ikinci VKN"si, yani hizmetten faydalanan ve ödemeyi yapan birim, alıcı (BuyerCustomerParty) olarak yazılır: faturanın **Kamu ve SGK Bilgileri** bölümündeki **Hizmetten Faydalanan Birim VKN / Adı**, boşsa müşterinin kendisi. Sözleşmeyi imzalayan birimle aynıysa boş bırakın. KAMU'da iade faturası gönderilebilir.
- **SGK** (Sosyal Güvenlik Kurumu, VKN 7750409379): müşterinin vergi numarası bu ise fatura tipi kendiliğinden SGK olur (tevkifatlıysa TEVKIFAT; GİB başka tip kabul etmez, SGK'ya iade faturası gönderilemez). Faturanın **Kamu ve SGK Bilgileri** bölümünde SGK'nın istediği alanlar girilir:
  - **SGK İlave Fatura Tipi**: SAGLIK_HAS (hastane), SAGLIK_ECZ (eczane), SAGLIK_OPT (optik), SAGLIK_MED (medikal), ABONELIK, MAL_HIZMET, DIGER;
  - sağlık gruplarında **Mükellef Kodu** ve **Mükellef Adı** (SGK'da tanımlı kod ve ad; yoksa kod 0000, ad ruhsattaki ad);
  - DIGER dışında **Dosya No** (evrak no, abone no ya da harcama referans no / harcama birim no; MEDULA'da üretilmemişse 0000);
  - sağlık ve abonelik gruplarında **Dönem Başı / Sonu**.
  Hangi grubun neyi istediği SGK e-Fatura Teknik Dokümanı'ndandır; e-Belgeye AccountingCost, ek belge referansı ve fatura dönemi olarak yazılır.
- **Yolcu beraberi eşya (Tax Free, 501)**: Türkiye'de oturmayan yolcuya KDV hesaplanarak yapılan satış. Senaryo YOLCUBERABERFATURA, fatura tipi ISTISNA; fatura Ticaret Bakanlığı'na gider (alıcı VKN 1460415308, posta kutusu yolcuberaberpk), yolcu ayrıca alıcı olarak yazılır. Gerekenler:
  - faturanın Vergi Kategorisi GİB Kod Listeleri → Muafiyet Kodu'nda **501**'e bağlı ve her kalemin KDV oranı %0'dan büyük (501'de KDV hesaplanır; %0 şablon reddedilir);
  - faturanın **Yolcu Beraberi (Tax Free)** bölümü (e-Belge sekmesi): yolcunun adı, soyadı, uyruğu (ülke; e-Belgeye ISO kodu yazılır), pasaport no ve pasaportun veriliş tarihi; yolcunun adresi faturanın müşteri adresidir;
  - TR GIB eBelge Company Settings → **Yolcu Beraberi (Tax Free)**: KDV iadesini yapan aracı kurum (vergi numarası ve varsayılan adresi olan bir Tedarikçi) ve aracı kurumun posta kutusu etiketi.
  Yolcu beraberi faturanın iadesi e-Belgeye aktarılmaz (iptal / iade aracı kurumla yapılır).
- **Tevkifat**: şablondaki tevkifat koduyla TEVKIFAT tipinde yazılır; tevkif edilen KDV ayrı gösterilir, ödenecek tutar ondan arındırılır.
- **Bedelsiz mal**: net tutarı 0 olan ve başka kodu olmayan KDV satırına GİB kodu 351 ("KDV - İstisna Olmayan Diğer") otomatik yazılır; fatura SATIS kalır.
- **Tutar olarak girilen KDV**: KDV satırı "Actual" ise ERPNext'in satırlara dağıttığı tutar olduğu gibi yazılır; oran, tutarın satır net tutarına bölümüdür.
- **İndirim**: satır indirimi ve fatura altı indirim, satırda indirim (AllowanceCharge) olarak görünür; birim fiyat liste fiyatıdır.
- **Yazıyla tutar**: e-belge notunda ödenecek tutar yazıyla, şirket dilinde yer alır. Türkçede resmi biçimdedir: "Yalnız Kırküçbindörtyüzyirmibeş TL Seksen Kuruş" (rakamlar bitişik, büyük İ/I Türkçe kurala göre; dövizde "Yalnız Binikiyüzdoksaniki EUR Kırk Cent"). ERPNext'in belgelerdeki yazıyla tutarı (In Words) da "Yalnız" ile başlar.
- **Döviz**: fatura dövizinde yazılır; satır KDV'lerinin toplamı her zaman başlığa eşittir.
- **Notlar**: e-belge notları yazıyla tutar ve Açıklama (Remarks) alanıdır. Başka bir uygulama `trebelge_invoice_notes` kancasıyla notları kendisi oluşturabilir (ör. kur, vade, banka hesapları). Notlar ve elle eklenecek notlar e-Belge sekmesindeki **e-Belge Notları** tablosundadır (aşağıya bakın).
- **Müşteri siparişi**: satış siparişinden gelen her satır kendi siparişini taşır: müşteri sipariş no, tarihi ve satış siparişinin adı. GİB numarayı yalnız tarihiyle kabul eder; siparişte biri boşsa sipariş yazılmaz. Bütün satırlar tek müşteri siparişinden geliyorsa sipariş belgenin tepesine de (`OrderReference`) yazılır, belgenin kendi **Müşteri Sipariş No** ve **tarihi** alanlarından (`po_no`, `po_date`); birden çok siparişte ya da siparişe bağlı olmayan satır varsa tepeye yazılmaz. Hiç satış siparişi yoksa yalnız belgenin kendi alanları tepeye yazılır. İade faturalarında da böyledir. Müşterinin **sipariş satır numarası**, e-Belge şirket ayarlarındaki **Satır No Alanı** seçiliyse ve doluysa yazılır; boşsa yazılmaz, yalnız şemanın satır no istediği yerde siparişteki satır sırası kullanılır. Aynı yerdeki **Müşteri Sipariş No ve Tarihi Birlikte Zorunlu** işaretliyse satış siparişinde biri girilince diğeri de istenir, eksikse sipariş onaylanmaz; tarihi eksik siparişler gönderim onayında listelenir. Satış siparişi satırının **teslim tarihi** sipariş terminidir: e-faturada satırın `Delivery/LatestDeliveryDate`, e-irsaliyede satırın `Shipment/Delivery/LatestDeliveryDate` alanına yazılır. E-faturada satırın teslim edildiği irsaliyenin tarihi (stok güncelleyen faturada faturanın tarihi) `Delivery/ActualDeliveryDate` olur. GİB'in standart görüntüsü yalnız tepedeki sipariş no'yu gösterir; satırdakini göstermek şablonun işidir.
- **İrsaliye**: faturanın irsaliyelerinin (Delivery Note) e-İrsaliye numarası (İrsaliye No) ve tarihi e-faturaya yazılır. GİB numarası olmayan irsaliye yazılmaz; e-İrsaliyesi kuyrukta ya da hatalı olan irsaliye gönderilmeden fatura gönderilemez.
- **Adres**: e-belgeye Adres (Address) kaydının adres satırları (StreetName), ilçesi, ili, posta kodu ve ülkesi yazılır. Başka bir uygulama `trebelge_address` kancasıyla bunları değiştirebilir veya mahalle, dış kapı no gibi alanları ekleyebilir; kanca gönderilen bütün e-belgelerde geçerlidir:

  ```python
  # hooks.py
  trebelge_address = ["uygulamam.ebelge.address"]

  # uygulamam/ebelge.py; alan adları UBL TR Address'tekilerdir
  def address(address, values: dict) -> dict:
      return {**values, "district": address.get("custom_mahalle"), "buildingnumber": address.get("custom_kapi_no")}
  ```
- **e-Arşiv gönderim şekli**: alıcının e-postası veya cep telefonu varsa ELEKTRONIK, yoksa KAGIT yazılır (kağıt çıktı imzalanıp teslim edilir). E-posta şu sırayla alınır: fatura adresinin e-postası (faturadaki adres, yoksa carinin varsayılan fatura adresi), carinin varsayılan e-postası, faturadaki kişinin e-postası.
- **Alış iadesi**: alış faturasından yapılan iade (Debit Note) tedarikçiye IADE (tevkifatlıysa TEVKIFATIADE) faturası olarak yazılır. Asıl alışta tedarikçinin fatura numarası (Bill No, GİB biçiminde 16 karakter) ve tarihi, tedarikçi adresi gerekir. Adres iade belgesinden değil tedarikçi kartından okunur: karta atanmış birincil adres, yoksa varsayılan fatura adresi, o da yoksa belgedeki adres; belge onaylandıktan sonra kartta değişen adres e-Belgeye yansır. Tevkifat ya kalem vergi şablonundaki tevkifat koduyla ya da gelen e-faturadan oluşturulan alışta tutar olarak girilmiş olabilir; ikincisinde tevkifat kodu ve oranı asıl alışın **e-Belge Vergisi** satırından alınır ve bütün kalemlere uygulanır. Tutar olarak girilmiş ama e-faturadan gelmemiş tevkifat (oranı bilinmeyen) ya da birden çok tevkifat kodu içeren alışın iadesi gönderilemez.

### e-İrsaliye

- **İrsaliye (Delivery Note)**: teslimat adresi (posta kodu dolu), şoför + araç plakası ya da taşıyıcı gerekir. İsimsiz kişiye sevkte irsaliyede alıcı kişi (Contact) seçilir.
- **Sıcak satış (Stock Entry)**: alıcısı sevk anında bilinmeyen mal araca yüklenirken Material Transfer tipinde stok hareketi yapılır; kaynak ve hedef depo adresi, Şoför ve Araç Plakası alanları dolu olmalıdır. İrsaliye "Muhtelif Müşteriler" (VKN 5555555555) adına yazılır.

### Gelen e-Belgeleri yeniden alma

Gelen e-Fatura veya e-İrsaliye sistemde eksikse (silinmiş ya da hiç kaydedilmemişse), entegratörün kendi şirket ayarları ekranındaki **Gelen e-Belgeleri Yeniden Al** düğmesiyle (örneğin **İzibiz Şirket Ayarları**, **İş Net Şirket Ayarları**) o entegratörden yeniden alınabilir. e-Belge türünü ve başlangıç tarihini seçin: entegratör o tarihten bugüne gelen belgeleri, daha önce alınmış olanlar dahil, yeniden listeler. Sistemde olmayanlar eklenir, olanlar değişmez. İş arka planda yürür; bitince sonuç ekranda ve bildirimlerde gösterilir. Yönetim işidir: şirketin e-Belge Şirket Ayarları'nı değiştirebilenler (Sistem Yöneticisi) kullanabilir; düğme, entegratör uygulaması bunu destekliyorsa ve o şirket için açıksa görünür.

### Red durumlarını sorgulama

Şirketin **e-Belge Şirket Ayarları** ekranındaki **Red Durumlarını Sorgula** düğmesi, seçilen tarihten bugüne gönderilen ve gelen bütün ticari e-Faturaların (TICARIFATURA) red durumunu entegratörden yeniden sorar ve reddedilenlerin ERPNext faturalarını iptal eder (bkz. **Reddedilen e-Belgelerin belgeleri**). Onay sorulur.

- **Gönderilenler:** her faturanın durumu sorulur; kabul edilmiş olanlar ile **Eşleştir** ya da GİB Portal ile kaydedilenler de (bunlarda yalnız ret yazılır, kaydın başka bilgisi değişmez).
- **Gelenler:** yanıtı kayıtlı olmayan her faturaya verilen yanıt sorulur; örneğin entegratör portalında verilmiş bir RED böyle bulunur.
- Sonra o tarihten beri reddedilmiş her faturanın (yeni bulunan ya da önceden bilinen) satış, alış ya da satış iadesi faturası hâlâ onaylıysa iptal edilir.

İş arka planda yürür; bitince sorgulanan, reddedilen, iptal edilen ve iptal edilemeyen faturalar ekranda ve bildirimlerde gösterilir. Yönetim işidir: düğme, ayarları değiştirebilenlere ve entegratör seçiliyken görünür. e-İrsaliyeler bu sorguya girmez.

### e-Belge Durumu

Satış faturası, irsaliye, alış (iade) faturası ve stok hareketinde **e-Belge Durumu** alanı belgenin en son e-Belge gönderim kaydının durumunu gösterir (Kuyrukta, Gönderildi, Tamamlandı, Kabul Edildi, Reddedildi, Hata, İptal Edildi...). UBL-TR belgesinin kendisinde durum yoktur; durumu entegratör bildirir ve her entegratör kendi ifadesini kullanabilir. Alan salt okunurdur, entegrasyon yazar; listede sütun ve filtre olarak kullanılabilir. Boşsa belge e-Belge olarak gönderilmemiştir.

### e-Belge Notları

Satış faturası, alış iadesi (Debit Note) ve irsaliyenin e-Belge sekmesindeki **e-Belge Notları** tablosu, e-Belgeye yazılacak notları (UBL `cbc:Note`) sırasıyla gösterir:

- **Otomatik** satırlar belgeden oluşturulur: faturada yazıyla tutar, Açıklama (Remarks) ve başka uygulamaların eklediği notlar (ör. kur, vade); irsaliyede Açıklama. Her kayıtta yeniden oluşturulur; değiştirilemez, silinemez. Değişmesi gerekiyorsa belgenin kendisini (tutar, açıklama...) değiştirin.
- **Elle** satırlar sizin notlarınızdır (ör. teslimat bilgisi). Tabloya satır ekleyin; Kaynak kendiliğinden "Elle" olur. Bu satırlar otomatik notlardan sonra, tablodaki sırayla e-Belgeye yazılır. Belge onaylandıktan (Submit) sonra da, gönderilene kadar eklenip değiştirilebilir.
- Belge e-belge olarak gönderildikten sonra tablo değiştirilemez.

**İstisna kodlarının yasal notları:** bir istisna kodunun yasal açıklaması (ör. 701'de "KDV tahsil edilmemiştir", 702'de DİİB'in tarih ve sayısı) her faturaya elle yazılmak zorunda değildir. **GİB Kod Listeleri → Muafiyet Kodu** içinde kodun kaydını açıp **e-Belge Notu Şablonu** alanına metni yazın. Bu kodu taşıyan her satır için not, otomatik satırların sonuna eklenir. Metni aynı olan satırlar tek notta toplanır ve not satır numaralarıyla başlar (ör. `Kalem 1, 2: Belge No: …`); numaralar şablona yazılmaz. Şablon boşsa not yazılmaz (varsayılan budur; trebelge hazır metin getirmez).

Şablon Jinja'dır; şu değerler kullanılabilir:

| Değer | Ne |
| --- | --- |
| `doc` | fatura (ör. `doc.customer_name`, `doc.posting_date`) |
| `row` | fatura satırı (ör. `row.item_name`, `row.qty`, `row.idx`) |
| `code` | istisna kodu |
| `diib` | satırın DİİB'i: `diib.belge_no`, `diib.belge_tarihi` (şirketin ülkesinin tarih biçiminde), `diib.party_name`, `diib.tax_id` (satırda DİİB yoksa boş) |
| `line_code` | satırın DİİB Satır Kodu, GİB'e gittiği gibi 11 hane (26206176013) |
| `line_code_dotted` | aynı kod DİİB'de yazıldığı gibi, noktalı (26.2.06176.013) |
| `diib_tanim` | kalemin müşteriye göre DİİB Tanımı (Item → Customer Items) |
| `gtip` | kalemin GTİP'i |
| `format_date(...)`, `format_number(..., ondalık)` | başka bir tarihi ya da sayıyı şirketin ülkesinin biçiminde yazar (ör. `format_date(doc.posting_date)`, `format_number(row.qty, 0)`) |

Örnek (702): `{% if diib %}{{ diib.belge_tarihi }} tarih ve {{ diib.belge_no }} sayılı DİİB kapsamında teslim edildiğinden KDV tahsil edilmemiştir. DİİB Tanım: {{ diib_tanim }} DİİB SATIR NO: {{ line_code_dotted }} GTIP NO: {{ gtip }}{% endif %}`

Şablonda hata varsa kayıt sırasında not eski hâliyle kalır; gönderimde hata, kodu ve satırıyla gösterilir.

**Tarih ve sayı biçimi**: notlarda ve gelen e-Belgelerden ERPNext kayıtlarına yazılan metinlerde (ör. satırdaki parti son kullanma tarihi, gelen faturanın vergi tutarları) tarih, saat ve sayılar şirketin ülkesine göre yazılır: tarih ve saat biçimi **Ülke** kaydından (Date Format, Time Format), sayı biçimi ülkenin para biriminin **Para Birimi** kaydından (Number Format). Ülke kaydında boş olan biçim Sistem Ayarları'ndan alınır. Kullanıcının kendi ayarları e-Belge metnini değiştirmez. XML'in kendisi GİB'in istediği biçimde kalır (tarih YYYY-AA-GG, ondalık nokta); PDF'te tarihlerin nasıl görüneceğini görsel şablon belirler.

Notların e-Belgede nasıl göründüğünü **e-Belge → PDF Önizle** ile (satış faturası ve irsaliyede **XML Önizle** ile de) görebilirsiniz. Gönderimde otomatik notlar o anki belgeden yeniden oluşturulur.

### İmzalı e-Belgeyi yazdırma

İmzalanmış bir e-Belgesi olan satış faturası, irsaliye, alış (iade) faturası ve stok hareketinde **e-Belge** menüsünde **Yazdır** çıkar. İmzalı e-Belgenin PDF'i açılır ve bilgisayarınızın yazdırma penceresi gelir. Teslim şekli ne olursa olsun (kağıt ya da elektronik e-Arşiv, e-Fatura, e-İrsaliye) yalnız imzalı belge yazdırılır; imzalanmamış, hata almış ya da iptal edilmiş bir gönderim için düğme çıkmaz. Kağıt teslimli e-Arşiv faturası alıcıya bu çıktıyla verilir.

### e-Belgenin XML'i ve PDF'i

e-Belgenin kendisi UBL kaydıdır (**UBL TR Invoice**, **UBL TR Despatch Advice**, **UBL TR Receipt Advice**; adı belgenin ETTN'si): hangi entegratörle gelmiş ya da gönderilmiş olursa olsun, XML'i ve PDF'i bu kayda eklenir. Gelen belge okunurken eklenir; gönderilen belgede entegratöre verilen kopya ve imzalı kopya arşivlenirken eklenir. PDF entegratörün verdiği dosyadır, yoksa XML'in taşıdığı şablonla üretilir. ERPNext belgesine (fatura, irsaliye) yalnız PDF eklenir; ERPNext belgesi silinse de UBL kaydı ve dosyaları kalır. Dosyalar belge numarasıyla adlandırılır (`GVN2026000043160.pdf`); aynı numarayla içeriği farklı ikinci bir dosya (örneğin entegratörün PDF'i ve şablonla üretilen PDF) diskte ayrı bir adla saklansa da kayıtta yine numarayla görünür.

### Belge silindiğinde e-Belge dosyaları korunur

Satış faturası, alış faturası, irsaliye, alış irsaliyesi veya stok hareketi silindiğinde ekli dosyaları (e-Fatura PDF'i veya XML'i, GİB Portal paketi, "Eşleştir" ile eklenen XML) silinmez: **Dosya** listesinde **Home → Silinen Belge Ekleri** altında, silinen belgenin adını taşıyan klasöre taşınır. Dosyayı yeniden oluşturduğunuz belgeye eklemek için klasörden indirip ekleyin.

Belgeye bağlı e-Belge kayıtları da silinmez:

- **Gelen e-Belge** silinen belgeden ayrılır; belge ondan oluşturulmuşsa yeniden "işlenmedi" durumuna döner.
- **Gönderilmiş e-Belgesi olan belgeyi** (GİB Portal paketi ve "Eşleştir" ile eşleşenler dahil) yalnız **Sistem Yöneticisi** silebilir; onaylı belge önce iptal edilir. Gönderim kuyruğundaki belge silinemez. e-Belgenin gönderim kaydı, GİB'deki durumu ve arşivi olduğu gibi kalır; kayda silinen belgenin adı yorum olarak yazılır ve durumu izlenmeye devam eder.

### Silinen belgenin e-Belgesini yeniden bağlama

Belgesi silinmiş bir gönderim kaydı (**TR GIB Giden e-Belge**) iki yolla başka bir ERPNext belgesine bağlanır:

- Kayıttaki **Belgeye Bağla** düğmesiyle belgeyi seçerek;
- e-Belgenin XML'ini **Eşleştir** ile yükleyerek (aşağıda, e-Belge dosyalarını eşleştirme).

**Belgeye Bağla** ile seçilecek belge onaylı, aynı şirketin ve aynı müşterinin ya da tedarikçinin olmalıdır. e-Fatura ve e-Arşiv satış faturasına ya da alış iadesine, e-İrsaliye irsaliyeye ya da stok hareketine bağlanır. Bağlanan belge e-Belgenin numarasını, ETTN'sini ve PDF'ini alır, gönderime kapanır (yeniden gönderilmez) ve durumu kaydı izler. Kayıt hâlâ bir belgeye bağlıysa, o belge iptal edilmiş olsa da düğme çıkmaz.

### Parti (lot) ve seri numaraları

Partili (Batch) kalemlerde satırın partileri e-Fatura, e-Arşiv ve e-İrsaliye'ye yazılır: her parti için **Parti No** (Batch ID), partinin **son kullanma tarihi** ve **üretim tarihi** (Batch → Manufacturing Date; varsa), satırın Serial and Batch Bundle'ındaki sırayla. Seri numaralı kalemlerde her seri no ayrıca yazılır (`ItemInstance/SerialID`), aynı sırayla ve bir kez. İrsaliyeden yapılan ve stok hareket ettirmeyen faturada partiler irsaliye satırından, iadelerde iade satırının kendisinden alınır. Partisiz ve serisiz satırlarda bu bilgi yazılmaz. Satış faturasında **e-Belge Bilgileri → Lot Numarasını Gönder** işareti kaldırılırsa o faturanın partileri (tarihleriyle) yazılmaz; seri numaraları yazılmaya devam eder. İşaret başlangıçta vardır ve belge gönderilene kadar, onaydan sonra da değiştirilebilir. GİB'in standart görseli parti ve seri numarasını göstermez; göstermek için serinin kendi görsel şablonunu kullanın.

### Belgelerin e-Belge kayıtları

Satış ve alış faturası, alış irsaliyesi, irsaliye ve stok girişinin **Bağlantılar (Connections)** bölümünde **e-Belge** grubu, belgenin gönderim kayıtlarını (TR GIB Giden e-Belge) ve ondan yapılmış ya da ona gelen e-belgeleri (TR GIB Gelen e-Belge: alınan fatura, irsaliye, irsaliye yanıtı, iade) gösterir. Gelen bir e-belgeden yapılan alış faturası, alış irsaliyesi ve satış iadesinin başında **Kaynak e-Belge** satırı vardır: belge türü, numara, ETTN ve yanıt durumu; tıklanınca gelen kayıt açılır.

### Müşteri ve tedarikçide e-Belgeler

Customer ve Supplier formunun **Connections** sekmesinde **e-Belge** grubu, o müşteri ya da tedarikçiye bağlı e-Belge kayıtlarını sayısıyla gösterir; tıklayınca liste bu müşteri ya da tedarikçiye süzülmüş açılır. trebelge burada müşteriye ya da tedarikçiye gönderilen (**TR GIB Giden e-Belge**) ve ondan gelen (**TR GIB Gelen e-Belge**) kayıtları gösterir. Kayıtlar yalnız müşteri ya da tedarikçi alanı dolu olduğunda görünür. Kaydı okuma yetkiniz olmayan türler gösterilmez.

Satış faturası, alış faturası, alış irsaliyesi ve irsaliyenin **Connections** sekmesinde de **e-Belge** grubu vardır: belge için gönderilen e-Belge kaydı (**TR GIB Giden e-Belge**) ile belgenin oluşturulduğu ya da bağlandığı gelen e-Belge (**TR GIB Gelen e-Belge**: alış faturasında gelen e-Fatura, alış irsaliyesinde gelen e-İrsaliye, satış iadesinde müşterinin iade faturası, irsaliyede müşterinin İrsaliye Yanıtı). Tıklayınca kayıt açılır.

**Müşterinin İrsaliye Yanıtı irsaliyede:** gönderdiğimiz e-İrsaliyeye müşterinin İrsaliye Yanıtı gelince, onaylı irsaliyenin (Delivery Note, sıcak satışta Stock Entry) formunda **İrsaliye Yanıtı** bölümü görünür: sonuç (Tam Kabul, Kısmi Kabul, Red), yanıt kaydının bağlantısı ve her satır için kabul, eksik, red ve fazla miktarlar, birim ve red nedeni.

## Görsel şablonlar

Her serinin şablonu **TR GIB eBelge Company Settings → Seriler** tablosunda seçilir; boş bırakılırsa GİB'in standart şablonu kullanılır (`trebelge/gib/xslt/fatura.xslt`, `irsaliye.xslt`). Şablonlar **e-Belge Şablonları** listesindedir: belge türünü ve XSLT dosyasını girip kaydı onaylayın (Submit), sonra seride seçin. Bir serinin kullandığı şablon iptal edilemez. Bir şablon en çok 1 MB, içindeki her görsel en çok 60 KB olabilir.

Görünüm (PDF Önizle, gelen belgenin görünümü) şu sırayla üretilir: belgenin şablonu; şablon yoksa ya da hata verirse GİB'in standart şablonu (belgede not düşülür); GİB şablonu olmayan irsaliye yanıtında özet tablo. Şablonlar dosya ve ağ erişimi kapalı olarak çalıştırılır.

## e-Belge gönderimine kapalı belgeler

Devreye alma sırasında sisteme girilen ya da başka bir sistemden e-belge olarak gönderilmiş belgeler yeniden gönderilmemelidir. Satış Faturası, Alış Faturası (iade), İrsaliye (Delivery Note) ve Stok Hareketi (Stock Entry, depolar arası sevk) belgelerinde **e-Belge Gönderimine Kapalı** kutusu vardır. Kutu işaretli belge hiçbir yoldan (entegratör, Doğrudan Entegrasyon, GİB Portal paketi) e-belge olarak gönderilmez; XML ve PDF önizlemesi de yapılmaz.

- **Tek belge:** belgede kutuyu işaretleyip kaydedin. Kutu onaylanmış belgede de değiştirilebilir.
- **Toplu:** belgenin listesinde belgeleri seçin, **İşlemler → e-Belge Gönderimine Kapat** (geri almak için **e-Belge Gönderimine Aç**). Listede **e-Belge Gönderimine Kapalı** süzgeciyle kapalı belgeleri görebilirsiniz. 20'den çok belge arka planda işlenir; bitince bildirim gelir. Her belge tek tek kaydedilir; kaydedilemeyenler nedeniyle birlikte listelenir.
- **Açılış faturaları** (Açılış Kaydı = Evet) her zaman kapalıdır; kutu kendiliğinden işaretlenir ve kaldırılamaz.
- Açılış faturasının **iadesi** kapalı sayılmaz: ERPNext iadeye de Açılış Kaydı = Evet yazar, ama iade bugün düzenlenir ve e-belge olarak gönderilir. Gönderim için asıl faturanın e-belge numarası gerekir: satışta asıl faturanın **Fatura No**'su, alışta **Supplier Invoice No**'su. Başka yoldan gönderildiyse iadede kutuyu işaretleyin.
- **Gönderilmiş** bir belge kapatılamaz, kapalıyken gönderilmiş sayılan bir belge de açılamaz.
- Gönderime kapalı bir irsaliye, faturasının gönderilmesini durdurmaz. İrsaliye No'su GİB biçimindeyse faturada yine irsaliye referansı olarak yazılır.

## e-Belge dosyalarını eşleştirme

Başka bir sistemden (eski entegratör, entegratör portalı, GİB Portalı) gönderilmiş ya da gelmiş e-Fatura, e-Arşiv, e-İrsaliye ve İrsaliye Yanıtı XML'leri sisteme alınabilir. Gönderilmiş olanlar ERPNext belgelerine eşleştirilir (gönderilmiş sayılır, yeniden gönderilmez); gelmiş olanlar gelen e-Belge olarak saklanır.

1. **e-Belge → Ayarlar → e-Belge Dosyalarını Eşleştir** (UBL TR Process Files) ekranında **XML ya da ZIP** alanına dosyayı yükleyin: tek bir XML ya da çok sayıda XML içeren bir ZIP.
2. **Eşleştir** düğmesine basın. Dosya arka planda açılır; yüklenen ZIP silinir, içindeki her XML **Home/e-Belge Yüklemeleri/<yükleme>** klasörüne ayrı bir dosya olarak çıkarılır ve **e-Belge Dosyaları** listesinde bir satır olur. Satırlar dakikada bir, sırayla işlenir; bitince bildirim gelir ve sonuç **Son eşleştirme** alanına yazılır.

Açarken her XML'in içerik özeti (hash) sistemdeki dosyalarla karşılaştırılır:
- dosya bir e-Belge kaydında zaten varsa "zaten var" yazılır, çıkarılmaz ve okunmaz;
- önceki bir yüklemede varsa o satır yeniden denenir, dosya yeniden çıkarılmaz;
- aynı ZIP içinde iki kez varsa bir kez alınır.

Her dosyada yön taraflardan bulunur: gönderen bu sistemdeki bir şirketse **Giden**, alıcı ise **Gelen**; ikisi de değilse dosya atlanır. ETTN'si sistemde kayıtlı bir e-Belge ise satır **Zaten Var** olur.

**Giden dosyalar** şu belgeyle eşleştirilir:
- e-Fatura, e-Arşiv: onaylanmış Satış Faturası (**Fatura No**) ya da alış iadesi faturası (**e-Belge No**);
- e-İrsaliye: onaylanmış İrsaliye (**İrsaliye No**) ya da depolar arası sevk Stok Hareketi (**e-Belge No**; alıcı şirketin kendisidir).

XML'deki numara belgenin numarası olmalı, XML'deki alıcının vergi numarası (VKN ya da TCKN) belgedeki müşterinin ya da tedarikçinin vergi numarası olmalı, gönderen de belgenin şirketi olmalı. Yalnız bu koşulları sağlayan tek bir belge varsa eşleştirilir (**Eşleştirildi**). Eşleşen belgede:
- **e-Belge ETTN** alanına XML'in ETTN'si yazılır; belge gönderilmiş sayılır, e-Belge alanları (posta kutusu, seri, senaryo) değiştirilemez;
- **e-Belge Gönderimine Kapalı** işaretlenir; numara alanı boşsa XML'deki numara yazılır;
- XML belgenin e-Belgesi olarak saklanır: UBL kaydına okunur, **TR GIB Giden e-Belge** listesinde Entegratörü `eslestir`, durumu Tamamlandı olan bir gönderim kaydı açılır ve XML ile PDF'i e-Belge Arşivine ve UBL kaydına eklenir. Belgeye yalnız PDF eklenir. e-Faturada senaryo XML'deki senaryo (Ticari ya da Temel) olur.

**Eşleşmeyen dosyalar** (belge yok ya da birden çok aday var) **e-Belge → Ayarlar → Eşleşmeyen e-Belge Dosyaları** listesinde nedeniyle kalır. Dosyayı açınca XML'deki numara, tarih ve tutarın yanında aynı karşı tarafın henüz eşleşmemiş onaylı belgeleri (numara, tarih, tutar) listelenir. Tarih ve tutar kendiliğinden eşleştirmez: doğru belgeyi **Seç** ile siz seçersiniz; seçim belgeye ve dosyaya yorum olarak yazılır, belgeye ETTN yazılır. Belgeyi sonradan girdiyseniz ya da numarasını düzelttiyseniz **Yeniden Dene**'ye basın. Hiçbir ERPNext belgesi kendiliğinden oluşturulmaz ya da kapatılmaz.

**Gelen dosyalar** (e-Fatura, e-İrsaliye, İrsaliye Yanıtı) entegratörden gelmiş gibi gelen e-Belge olarak saklanır (**Saklandı**); Entegratörü `dosya` olur. Bu kayıtlar entegratöre sorulamaz ve entegratör üzerinden yanıtlanamaz; PDF'leri XML'den çizilir. Numarası girilmiş alış faturaları ve alış irsaliyeleri iş bitince onlara bağlanır.

Uygulama Yanıtı dosyaları ve bizim gönderdiğimiz yanıtlar henüz işlenmez (**Atlandı**).

Eşleşen ya da saklanan dosya e-Belge kaydına taşınır: kayıt aynı dosyayı tutar, yükleme klasöründeki kopyası silinir. Eşleşmeyen dosya yükleme klasöründe kalır.

### Entegratör portalında kesilmiş belgeler (Gönderilmiş e-Belgeleri Al ve Eşleştir)

Entegratörün kendi portalında ya da başka bir sistemle kesilmiş e-Belgeleri dosya indirmeden almak için entegratörün şirket ayarlarındaki (örn. **İzibiz Şirket Ayarları**) **Gönderilmiş e-Belgeleri Al ve Eşleştir** düğmesi kullanılır: e-Belge türü ve dönem (en çok bir yıl) seçilir. Entegratör, şirketin o dönemde gönderdiği belgeleri verir; her biri yukarıdaki dosyalar gibi işlenir:

- sistemde olan (aynı dosya ya da aynı ETTN) **Zaten Var** olur, değişmez;
- aynı numara ve müşterideki tek belgeyle eşleşen ona bağlanır, gönderime kapanır ve e-Belgesi saklanır. Gönderim kaydında entegratör **o entegratördür** (`eslestir` değil): durumu trebelge'nin gönderdikleri gibi izlenir, alıcının RED'i yakalanır;
- eşleşmeyen **e-Belge Dosyaları** listesinde adaylarıyla sizin seçiminize kalır.

Hiçbir ERPNext belgesi kendiliğinden oluşturulmaz ya da kapatılmaz. Düğme, şirketin e-Belge Şirket Ayarları'nı değiştirebilenler içindir; iş arka planda yürür, bitince bildirilir.

**Her gün almak için** TR GIB eBelge Company Settings → **Gönderilmiş e-Belgeleri Her Gün Al (gün)** alanına gün sayısı yazılır (örn. 3: her gün son 3 gün). 0 (varsayılan) kapalıdır.

## Entegratörle gönderme

Şirketin Entegratörü web servisle gönderiyorsa onaylı belgede **e-Belge → Entegratöre Gönder** düğmesi çıkar (onay sorulur; GİB'e giden belge iptal edilemez):

| Belge | Giden e-Belge |
| --- | --- |
| Satış faturası | e-Fatura (müşteri e-Fatura kullanıcısıysa; ihracat GTB'ye), değilse e-Arşiv |
| Alış iadesi (Debit Note) | Tedarikçiye iade faturası: e-Fatura kullanıcısıysa TEMELFATURA, değilse e-Arşiv |
| İrsaliye (Delivery Note) | e-İrsaliye: müşteri e-İrsaliye kullanıcısıysa ona, değilse GİB'in sanal alıcısına (VKN 3900892152) |
| Sıcak satış (Stock Entry, Material Transfer) | e-İrsaliye, "Muhtelif Müşteriler" adına, GİB'in sanal alıcısına |

**e-İrsaliye kullanıcısı olmayan müşteri:** sanal alıcı e-İrsaliyeyi müşteriye iletmez. İrsaliyeyi kaydederken ve **Entegratöre Gönder** onayında bu söylenir; gönderim durmaz. Müşterinin e-posta adresi varsa, GİB belgeyi tamamladıktan sonra (Tamamlandı) ERPNext PDF'ini bu adrese bir kez gönderir; e-posta irsaliyenin geçmişinde, zamanı ya da hatası gönderim kaydında görünür. Gönderilemeyen e-posta 7 gün boyunca saatte bir yeniden denenir. Adres, irsaliye gönderilirken e-Arşiv'deki sırayla alınır: fatura adresi, müşteri kartı, belgedeki kişi. Adres yoksa çıktı malla birlikte verilir. ERPNext'te varsayılan bir giden e-posta hesabı (Email Account) gerekir. E-posta, sevk sırasında araçta bulundurulan çıktının yerine geçmez.

Belge **TR GIB Giden e-Belge** kaydında "Kuyrukta" olur; arka planda UBL-TR yeniden denetlenir, gönderilen kopya arşive alınır ve entegratöre verilir. Numara entegratörden (ya da serinin sayacından) gelir ve belgenin **Fatura No** / **İrsaliye No** alanına yazılır; o andan sonra numara, seri, senaryo ve posta kutusu değiştirilemez. Faturadaki irsaliyelerin e-İrsaliyesi gönderilmişse fatura onları numarasıyla anar; gönderilmemişse fatura gönderilmez. Belge formunda **e-Belge: <numara>** düğmesi kaydı açar.

Durum her 10 dakikada entegratöre sorulur (kayıtta **Durumu Sorgula** hemen sorar): Kuyrukta, Gönderildi, Tamamlandı, Kabul Edildi, Reddedildi (ticari fatura), Hata, İptal Edildi. **Hata**: neden kayıtta yazar; veriyi düzeltip yeniden **Entegratöre Gönder**. GİB'de hata alan fatura aynı numara ve ETTN ile yeniden gider; GİB'in reddettiği bir e-İrsaliye yeniden gönderilirse yeni bir belge (yeni ETTN) olur. İmzalanan e-Arşiv faturası ve e-İrsaliye kullanıcısı olmayan müşterinin e-İrsaliyesi alıcının e-postasına gönderilir (zamanı ve hatası kayıtta); her saat GİB'in tamamladığı belgelerin imzalı XML ve PDF'i arşive alınır. Entegratörün PDF'i hazır olunca kayda ve belgeye eklenir.

Gönderilmiş (Hata ya da İptal Edildi olmayan) belge iptal edilemez; düzeltme iade faturasıyla (irsaliyede yeni irsaliyeyle) yapılır. İki durum bunun dışındadır: alıcının reddettiği belge kendiliğinden iptal edilir, elle de iptal edilebilir (bkz. **Reddedilen e-Belgelerin belgeleri**); gönderilmiş irsaliyeyi, stok hareketini ve alış iadesini **Sistem Yöneticisi** uyarıyı onaylayarak iptal edebilir (aşağıda). **e-Arşiv** faturası kayıttaki **e-Arşiv İptal** (gerekçesiyle) ile entegratörde iptal edilir; durum İptal Edildi olur, ardından fatura iptal edilebilir. Gönderim kayıtları silinemez; bağlı olduğu ERPNext belgesini yalnız Sistem Yöneticisi silebilir (bkz. **Belge silindiğinde e-Belge dosyaları korunur**).

**Düzeltilen (Amend) faturanın numarası:** iptal edilen faturanın **Fatura No**'su düzeltilen faturaya olduğu gibi geçer; iptal edilenin numarasına ek yazılır (ilk faturada **-0**, sonraki iptallerde **-1**, **-2** …) ve yorum düşülür. Geçerli faturada her zaman e-Belgenin kendi numarası olur: ona elle "-1" eklemeyin; eklenirse kaydederken kaldırılır. Düzeltilen taslak silinirse numara iptal edilen faturaya geri yazılır. İptal edilen fatura için trebelge'den e-Belge gönderilmişse (ör. alıcının reddettiği fatura) numara onda kalır: düzeltilen fatura yeni bir e-Belgedir ve numarasını gönderilince alır.

### Gönderilmiş irsaliyeyi Sistem Yöneticisinin iptal etmesi

Sistem Yöneticisi, e-Belgesi gönderilmiş irsaliye, stok hareketi ya da alış iadesinde **İptal**'e basınca uyarı çıkar; **Yine de iptal et** belgeyi iptal eder. Yalnız ERPNext'teki belge iptal edilir: **entegratördeki ve GİB'deki e-Belge iptal olmaz**, gönderim kaydı ve durumu değişmez. İrsaliyede ve stok hareketinde mallar ERPNext'te stoğa geri döner, e-İrsaliye ise onları sevk edilmiş göstermeye devam eder. Mal gerçekten sevk edildiyse irsaliyeyi iptal etmeyin. Kimin ne zaman iptal ettiği belgeye yorum olarak yazılır. Kuyruktaki belge iptal edilemez.

### Alıcının yanıtı (KABUL / RED)

Alıcı ticari faturamızı yanıtlayınca gönderim kaydının durumu **Kabul Edildi** ya da **Reddedildi** olur; redde alıcının gerekçesi kaydın durum açıklamasına yazılır. Entegratör alıcının Uygulama Yanıtı belgesini veriyorsa yanıt, kendi ETTN'si ve numarasıyla gelen e-Belge olarak saklanır: kenar çubuğunda **Gelen → Gelen Uygulama Yanıtları**. Yanıt ve gönderim kaydı birbirine bağlıdır. Yanıt belgesi henüz alınamadıysa gönderimden sonraki 90 gün boyunca yeniden istenir. Yanıt belgesini vermeyen entegratörde yalnız durum ve verdiyse gerekçe görünür.

## Gönderilen belgelerin arşivi

Gönderilen her e-belge **TR GIB e-Belge Arsivi** listesinde XML'i, PDF'i ve görsel şablonuyla saklanır. Kayıtlar ve dosyaları değiştirilemez, iptal edilemez ve silinemez. İki tür kopya vardır:

- **Gönderilen**: entegratöre verilen, henüz imzalanmamış belge.
- **İmzalı**: yasal asıl olan imzalı belge; GİB belgeyi tamamladıktan sonra, entegratör uygulaması destekliyorsa saklanır.

## Gelen belgeler

trebelge gelen e-fatura, e-irsaliye ve irsaliye yanıtı XML'ini okuyup UBL TR kayıtlarına yazar. Entegratör uygulaması bunlardan taslak ERPNext belgeleri oluşturur:

- **Kalem eşleştirme**: satır yalnız kod ya da ad birebir tutuyorsa ERPNext kalemine bağlanır (kalemin tedarikçi parça numarası = gönderenin kodu, ya da gönderenin yazdığı alıcı kodu = ERPNext kalem kodu, ya da tedarikçinin kalem adı daha önce o kaleme eşleştirilmiş). Alış faturası kaydedilince tedarikçinin kalem adı, seçilen kalemin **Supplier Items** tablosuna (**Supplier Part Name**) yazılır; aynı ad birden çok kalemde varsa kalemi kullanıcı seçer. Diğer satırlarda kalemi kullanıcı seçer; her satırda salt okunur **e-Belge Kalemi**, **e-Belge Miktarı**, **e-Belge Birimi** ve **e-Belge Birim Fiyatı** gönderenin yazdığını gösterir. Kalem seçilince e-belgedeki fiyat ve miktar geri yazılır; kaydederken e-belgeden farklı satırlar uyarılır (engellenmez).
- **Tedarikçi**: gönderen yalnız vergi numarasıyla (VKN/TCKN) eşleşir. Numarası hiçbir tedarikçide yoksa yeni tedarikçinin bilgileri (unvan, vergi no, vergi dairesi) e-belgeden gelir. Yeni tedarikçi kaydedilince, adresi yoksa, gönderenin en son e-belgesindeki adres varsayılan fatura adresi (Address) olarak açılır; telefon ve e-posta bu adrese yazılır, kişi (Contact) açılmaz. Ülke kodu yazılmamışsa Türkiye alınır. Vergi dairesi GİB koduyla ya da adıyla aranır; bulunamazsa kullanıcı seçer.
- **Alış faturası**: tedarikçi fatura no ve tarihi e-faturadan gelir; vade, e-faturada vade tarihi varsa odur, yoksa tedarikçinin ödeme koşulu fatura tarihinden sayılır (geç gelen fatura reddedilmez). Satır, kalemin **Item Supplier** parça numarası faturadaki satıcı kalem koduna eşitse o kaleme bağlanır; eşleşmeyen satır açıklama satırı olarak şirketin varsayılan gider hesabına yazılır. Vergi satırları e-faturadaki vergilerden (KDV, tevkifat, diğer) oluşur; şablon tanımı gerekmez. Her satırda salt okunur **e-Belge Vergisi** gönderenin yazdığı oranı, matrahı ve vergiyi gösterir. Taslağın **vergi kategorisi** tedarikçinin vergi kategorisidir, yoksa şirket ayarlarındaki **Alış Vergi Kategorisi**. Hesap sırasıyla satıra seçilen şablondan, alış şablonlarından (yalnız Alış kategorilerinde bağlı), aynı verginin son kaydedildiği hesaptan, KDV'de o oranda en çok kullanılan hesaptan gelir; bulunamazsa kullanıcı seçer. Kaydederken e-belgeden farklı vergi tutarları uyarılır (engellenmez).
- **Satırın kalem vergi şablonu (Ürün Vergisi)**: kalem vergi şablonunun **Vergiler** tablosunda her satıra **GİB Vergi Kodu** girilir (KDV 0015, ÖTV 0071, ÖİV 4080; tevkifat satırında tevkifat kodu, örn. 624). Aynı hesaba yazan birden çok vergi olabileceğinden kod hesaba değil şablon satırına girilir. Gelen e-faturanın her satırı, gönderenin o satırda yazdığı bütün (vergi kodu, oran) çiftlerini taşır: vergileri (örn. KDV 0015 %20 ve ÖTV 0071 %10,58) ve tevkifatı (tevkifat kodu ve KDV'nin tevkif edilen yüzdesi eksi oran olarak, örn. 624 %20 tevkifat için 624 / -20). Satıra, bütün satırları kodlu olan ve çiftleri satırınkilerle birebir aynı olan şablon önerilir; birden çok varsa kalem eşleşmişse ERPNext'in kaleme taslağın vergi kategorisi için verdiği şablon (Kalem → Vergi), o da uymuyorsa yalnız biri alış şablonuysa o önerilir; değilse kullanıcı seçer. Ürün Vergisi alanının listesinde satıra uyan şablonlar çıkar; uyan yoksa şirketin bütün şablonları. Normal vergi kodu ve oranıyla, tevkifat ise tevkifat kodu ve eksi tevkifat yüzdesiyle karşılaştırılır: 624 %20 tevkifatlı KDV %20'lik satıra, satırları 0015 / 20 ve 624 / -20 olan şablon önerilir. Satırlarına GİB vergi kodu girilmemiş şablon önerilmez. KDV'yi satış KDV'si hesabına (Root Type'ı Liability olan hesap) yazan şablon da, Alış yönlü bir kategoride listelenmemişse, önerilmez; gerekirse listeden siz seçebilirsiniz.
- **Satış iadesi** (gelen IADE / TEVKIFATIADE): müşterinin iade faturası, iade ettiği faturaya karşı taslak satış iadesi olur. Satırlar sırayla eşleştirilir: alıcı kalem kodu = kalem kodu; satıcı kalem kodu = müşterinin kalem kodu (Item → Customer Items); satıcı kalem kodu = kalem kodu; kalem adı.
- **Şirketin kendi DİİB'iyle alış (702)**: tedarikçi bize DİİB'imiz kapsamında ihraç kayıtlı satış yaptığında e-faturanın her satırındaki alıcı DİİB satır kodu (ALICIDIBSATIRKOD) taslak alış faturasının satırına **DİİB Satır Kodu** olarak yazılır ve satırda değiştirilemez (tedarikçinin e-faturasındaki koddur). Kod DİİB'in kendisini söylemez: şirketin tek bir onaylı DİİB'i varsa satırın **DİİB** alanına o yazılır ve DİİB'in aynı kodlu satırı **DİİB Satırı** olarak seçilir; birden çok varsa ya da hiç yoksa faturaya not düşülür ve DİİB'i kullanıcı seçer. 11 karakterden uzun kod satıra yazılmaz, notta gösterilir.
- **Alış irsaliyesi**: gelen e-irsaliyeden, teslim alınan ve reddedilen miktarlarla.
- **Önceki belgelerle eşleştirme**: ERPNext'te alış faturası alış irsaliyesine ya da satın alma siparişine, alış irsaliyesi siparişe karşı yapıldığı gibi, gelen e-faturanın satırı tedarikçinin açık **Alış İrsaliyesi** ya da **Satın Alma Siparişi** satırına, gelen e-irsaliyenin satırı açık sipariş satırına bağlanır (**Önceki Belge** sütunu). Bağlanan satır aynı şirketin, aynı tedarikçinin onaylı, kapanmamış belgesindendir; aynı kalem ve birimdedir; faturalanacak (e-fatura) ya da teslim alınacak (e-irsaliye) miktarı vardır. Sıra: kullanıcının seçtiği belge; e-belgenin satırda andığı sipariş satırı (sipariş no = sipariş adı, satır no = sipariş satırının sırası); e-belgenin andığı belgeler (e-faturadaki irsaliye numarasıyla tedarikçi irsaliye no'su aynı olan alış irsaliyeleri, andığı siparişler); yoksa tedarikçinin tüm açık belgeleri, önce irsaliyeler, en eskisi önce. Kalemi seçilmemiş satır, tedarikçi parça numarası satıcı kalem koduna eşit sipariş ya da irsaliye satırıyla eşleşir ve kalemini oradan alır. Eşleştirme belge gelince, tedarikçi bağlanınca ve **Önceki Belgelerle Eşleştir** düğmesiyle yapılır. Kullanıcı satırda önceki belgeyi değiştirebilir; kaydederken o belgede uygun satır aranır, yoksa uyarılır. Taslak alış faturası ve alış irsaliyesi bu satırlara karşı oluşur; onaylanınca sipariş ve irsaliyenin faturalanan, teslim alınan miktarları ERPNext'in kendi akışıyla güncellenir.

- **Kurulum Uyarıları**: e-fatura okununca, taslak alış faturasının şablonlarını ve hesaplarını kendisi bulması için gerekenler denetlenir ve kaydın **Kurulum Uyarıları** alanına yazılır: satırların vergilerine (GİB vergi kodu ve oran; tevkifatta tevkifat kodu ve eksi yüzde) birebir uyan, her satırında GİB Vergi Kodu olan bir kalem vergi şablonu yok; birden çok şablon uyuyor ama hiçbiri Alış yönlü bir kategoride değil (şablonu her seferinde siz seçersiniz); uyan şablonların hepsi KDV'yi satış hesabına yazıyor (önerilmez, siz seçersiniz); tevkifat kodu hiçbir şablona bağlı değil (tevkifat satırının hesabı bulunamaz); şirkette Alış Vergi Kategorisi yok ve tedarikçinin vergi kategorisi de boş. Uyarılar faturanın işlenmesini durdurmaz; taslak alış faturasına da not olarak yazılır. Kurulumu düzelttikten sonra **Kurulumu Kontrol Et** düğmesiyle alan yenilenir.

Tüm ERPNext belgeleri taslak olarak oluşur; kontrol edip onaylayan kullanıcıdır.

### Yanıt süreleri ve kayıt kararı

Ticari faturaya (TICARIFATURA) **Kabul Et** ya da **Reddet** ile, gelen e-irsaliyeye **Yanıtı Gönder** ile yanıt verilir. Süre belgenin şirketin posta kutusuna ulaştığı andan (**Ulaşma Zamanı**) başlar: ticari faturada **8 gün** (Türk Ticaret Kanunu 21/2; GİB e-Fatura Uygulaması Entegrasyon Kılavuzu), e-irsaliyede **7 gün** (GİB Entegrasyon Kılavuzu). Süresi geçen yanıtı GİB almaz; trebelge de göndermez ve nedenini yazar. Süresinde yanıtlanmayan ticari fatura kabul edilmiş sayılır.

- Gelen belgenin üstünde yanıt için son tarih ve kalan süre yazar (son 2 günde turuncu); süre dolduysa kırmızı uyarı çıkar.
- **Yanıt Durumu** alanı: **Yanıt Bekliyor**, **Yanıtlandı**, **Süre Doldu**. **Son Yanıt** sütunu listede görünür. Kenar çubuğundaki **Yanıt Bekleyenler** ve e-Belge ana sayfasındaki **Yanıt Bekleyen Gelen e-Belgeler** kutusu yanıt bekleyenleri gösterir. Süresi geçenler saatlik işle **Süre Doldu** olur.
- Son yanıt tarihine 2 gün ya da daha az kalan belgeler için, Gelen e-Belge'de yazma yetkisi olan kullanıcılara her gün bildirim gider.

Süresi içinde yanıtlanmamış ya da reddedilmiş bir ticari faturanın alış faturası olarak kaydedilip kaydedilmeyeceğine kullanıcı karar verir. Süresi dolmuş ve yanıtlanmamış fatura kabul edilmiş sayıldığından soru sorulmaz; durumu (TTK 21/2) yalnızca bilgi olarak yazar. **Alış Faturası Oluştur** düğmesinde ve alış faturası onaylanırken (elle girilen ve tedarikçi fatura no ile e-faturaya bağlanan faturalar dahil) durum gösterilir ve sorulur. **Devam Et** seçilirse karar (kim, ne zaman, o anki durum) gelen belgenin **Kayıt Kararı** bölümüne yazılır, gelen belgeye ve alış faturasına yorum olarak düşülür; **Vazgeç** seçilirse onaylama yapılmaz. Karar bir kez verilir; formun dışından (API, veri yükleme) onaylanan fatura, karar formdan verilene kadar onaylanmaz.

Yanıt bekleyen gelen belgeden (süresi dolmamış ve yanıtı gönderilmemiş ticari fatura ya da e-irsaliye) **Alış Faturası Oluştur**, **Alış İrsaliyesi Oluştur** ve **Satış İadesi Oluştur** çalışmaz: önce yanıt gönderilir. Yanıt gönderildikten ya da süre dolduktan sonra oluşturulabilir. Elle girilip tedarikçi fatura no ile bağlanan faturalar bu kuralın dışındadır.

### Reddedilen e-Belgelerin belgeleri

Reddedilen bir e-Belgenin ERPNext belgesi iptal edilir (silinmez), iki yönde de:

- **Biz reddettiğimizde:** ticari faturaya verdiğimiz RED entegratöre ulaşınca (ya da entegratör portalında verilmiş RED **Yanıtı Entegratörden Sorgula** ile bulununca) ondan oluşturulan alış faturası ya da satış iadesi; hiçbir kalemi kabul etmeyen İrsaliye Yanıtımız (**Red**) gönderilince alış irsaliyesi. **Kısmi Kabul**de alış irsaliyesi kalır.
- **Alıcı reddettiğinde:** gönderdiğimiz ticari faturaya alıcı RED verince (durum **Reddedildi**) satış faturası (iade faturamızda alış faturası); alıcı e-irsaliyemize hiçbir kalemi kabul etmeyen İrsaliye Yanıtı verince irsaliye. İhracat faturasına GTB'nin verdiği ret bu kurala girmez. Reddedilen belge elle de iptal edilebilir.

İptal edilen belgeye ve e-Belge kaydına yorum düşülür. İptal edilemeyen belge (ödeme, iade ya da sonraki bir belge bağlıysa) olduğu gibi kalır; nedeni iki belgeye yorum olarak yazılır ve e-Belge kullanıcılarına bildirim gider: elle iptal edin. Taslak belgeye de not düşülür; gerekmiyorsa silin.

Ne olduğu e-Belge kaydının **Red İşlemi** alanında durur: **İptal Edildi**, **İptal Edilemedi** (nedeni **Red İşlemi Notu**'nda) ya da **Taslak**. Son ikisi iş bekler:

- Kenar çubuğunda **Red Sonrası İptal Bekleyenler** (gelen ve giden) ve e-Belge ana sayfasında **Red Sonrası İptal Bekleyen Gelenler / Gidenler** kutuları bunları sayısıyla gösterir; e-Belge kullanıcılarına bekleyenler kaldıkça her gün bildirim gider.
- Satış faturası, alış faturası, alış irsaliyesi, irsaliye ve stok hareketinin üstünde kırmızı not çıkar: e-Belgesi reddedildi, iptal edilemedi (neden) ve e-Belge kaydına bağlantı.
- Engel kaldırılınca (örneğin ödeme bağlantısı çözülünce) e-Belge kaydındaki **İptal Etmeyi Yeniden Dene** belgeyi yeniden iptal etmeyi dener. Belge elle iptal edilince ya da taslak silinince durum kendiliğinden kapanır. Kural ret geldiği anda bir kez çalışır; önceden reddedilmiş belgeler için **Red Durumlarını Sorgula** kullanılır.

Reddedilen bütün gönderimler kenar çubuğunda **Giden → Reddedilen Giden e-Belgeler** listesindedir. Ret, e-Belgeyi silmez: gönderdiğimiz e-Belge de alıcının yanıtı da kalır.

#### Reddedilen faturanın irsaliyeleri

Alıcının reddettiği satış faturası iptal edilince (kendiliğinden, yeniden denemeyle ya da elle) onaylı irsaliyelerine de bakılır:

| İrsaliye | Ne olur | Rapordaki durum |
| --- | --- | --- |
| e-Belgesi yok | İptal edilir | **İptal Edildi** |
| e-Belgesi yok ama iptal edilemiyor (ör. sonraki bir belge bağlı) | Olduğu gibi kalır; nedeni yorum olarak yazılır, e-Belge kullanıcılarına bildirim gider | **İptal Edilemedi** |
| e-İrsaliye olarak gönderilmiş | Kendiliğinden iptal edilmez; her Sistem Yöneticisine görev (ToDo) açılır. İsterse elle iptal eder; irsaliye iptal edilince ya da silinince görev kapanır | **Sistem Yöneticisinde** |
| Başka bir onaylı faturada da var | Olduğu gibi kalır, yorum düşülür | **Başka Faturada** |

Hepsi **Reddedilen Faturaların İrsaliyeleri** raporunda (kenar çubuğu → Giden) görünür.

### Yanıtı entegratörden sorgulama

Yanıt ERPNext dışında (örneğin entegratörün portalında) verilmiş olabilir; o zaman gelen belge **Alındı** durumunda kalır. **Yanıt → Yanıtı Entegratörden Sorgula** (gelen belgede; ondan oluşan alış faturası ve alış irsaliyesinde **e-Belge → Yanıtı Entegratörden Sorgula**) belgenin geldiği entegratöre sorar:

- **Yanıt verilmişse** gelen belgeye yazılır (durum **Kabul Edildi** / **Reddedildi**, e-irsaliyede **Yanıtlandı**; yanıt ve zamanı), belgeye yorum düşülür. Entegratör yanıt belgesini de veriyorsa yanıt, kendi ETTN'siyle giden e-Belge olarak saklanır (imzalı XML ve PDF arşivde).
- **Yanıt verilmemiş ve süre dolmamışsa** son yanıt tarihi ve kalan süre yazar.
- **Süre dolmuşsa** ticari fatura TTK 21/2 gereği kabul edilmiş sayılır (yanıt verilemez); belge **Süre Doldu** olur.

Yanıt bekleyen (süresi dolanlar dahil) bütün gelen belgeler her gün arka planda sorgulanır; **Yanıt Sorgulama Zamanı** en son sorgulamayı gösterir. Yanıtı sorgulayamayan entegratörde düğme bunu söyler.

### Giden yanıtlar

Verdiğimiz yanıtlar kendi ETTN'si ve numarasıyla giden e-Belge olarak saklanır (**TR GIB Giden e-Belge**, belge türü **Uygulama Yanıtı** ya da **İrsaliye Yanıtı**): kenar çubuğunda **Giden → Giden Uygulama Yanıtları** ve **Giden İrsaliye Yanıtları**. Kayıt, yanıtlanan gelen belgeye bağlıdır (**Yanıtlanan Gelen e-Belge**; gelen belgede **Giden Yanıt**); durumu diğer giden belgeler gibi entegratörden sorulur (**Durumu Sorgula**, ayrıca her 25 dakikada); XML'i ve PDF'i e-Belge arşivinde ve UBL kaydındadır.

- **İrsaliye Yanıtı**: trebelge oluşturur, entegratör imzalayıp gönderir; her entegratörde giden kaydı oluşur. Bu sürümden önce gönderilenlerin kayıtları güncellemeden sonra arka planda oluşturulur.
- **Uygulama Yanıtı (KABUL / RED)**: trebelge oluşturur (kendi ETTN'si, Uygulama Yanıtı serisinden numara, red gerekçesi yanıtın açıklamasında), GİB kurallarına (XSD, şematron) göre denetler; entegratör imzalayıp gönderir. Entegratör uygulaması bunu henüz desteklemiyorsa yanıtı entegratör kendisi oluşturur; o yanıtın ETTN'si bilinmediği için giden kaydı oluşmaz, yanıt yalnız gelen belgede görünür (bu sürümden önce verilen KABUL / RED yanıtları da böyledir).

**Giden Yanıt Durumu** raporu (e-Belge → Raporlar) yanıt verilmesi gereken gelen belgeleri geliş tarihine göre listeler: TICARIFATURA e-faturalar (KABUL / RED, 8 gün) ve e-irsaliyeler (İrsaliye Yanıtı, 7 gün). Her satırda yanıt, son tarih, yanıt kaydı ve sonucu vardır: **Gönderildi**, **Kuyrukta**, **Hata** (yeniden gönderin), **Bekliyor** (süre içinde) ya da **Süre Doldu** (yanıt verilmedi; TTK 21/2 gereği kabul edilmiş sayılır). Üstteki özet gönderilen KABUL / RED sayılarını ve diğer sonuçları sayar. **Gelen e-Belge Durumu** raporunda da her belgenin yanıtı ve yanıt son tarihi görünür. Giden e-belge listesinde durumlar renklidir (Kuyrukta turuncu, Gönderildi mavi, Tamamlandı / Kabul Edildi yeşil, Reddedildi / Hata kırmızı).

Gelen belgenin görünümü gönderenin belgeye gömdüğü şablonla (XSLT) üretilir; şablon yoksa ya da uygulanamazsa GİB'in standart şablonu kullanılır (irsaliye yanıtında GİB şablonu olmadığından özet tablo). Dışarıdan gelen şablonlar dosya ve ağ erişimi kapalı olarak çalıştırılır. Her görünümde (önizleme, gelen belge) şablon hata verirse GİB'in standart şablonu kullanılır ve belgede not düşülür. PDF kütüphanesinin okuyamadığı bilinen bir stil yazımı (stil bloğunda `<!--` ya da `-->` ile hemen ardından gelen `@import`, `@charset`, `@namespace`) PDF çizilirken araya bir boşluk konarak düzeltilir; tasarım değişmez. Şablonun ürettiği sayfa yine de PDF'e dönüştürülemezse PDF GİB'in standart şablonuyla çizilir; sayfanın başına nedeni yazılır, ayrıntı **Hata Günlüğü**'ne ("e-Belge şablonu PDF'e dönüştürülemedi: <numara>") düşer.

## e-Belge kullanıcıları (GİB listesi dosyası)

Müşteri ve tedarikçilerdeki **eFatura kullanıcısı** ve **eIrsaliye kullanıcısı** işaretleri GİB kullanıcı listesinden güncellenir:

1. GİB portalından indirilen listeyi `private/files/KullaniciListesiXml/` klasörüne `newUserPkList.xml` ya da `newUserPkList.zip` olarak koyun.
2. Her gece 02:38'de liste arka planda okunur; elle başlatmak için **TR GIB eBelge Company Settings → Initiate eBelge Parties**. Dosya yoksa iş atlanır. Bitiş zamanı **Last Run** alanına yazılır.

Yalnız vergi numarası dolu, aktif cariler değişir.

**TR GIB eBelge Company Settings → GİB Listesinde Firmamız**: şirketin kendi kaydını listede arar ve gösterir: GİB'deki unvan, tür, hesap türü, ilk kayıt tarihi ve açılış/kapanış tarihleriyle tüm posta kutuları (kapanmış olanlar dahil). Entegratör değişiminde hangi posta kutusunun hangi entegratörde olduğunu görmek için kullanılır. GİB listesi posta kutularını (PK) içerir; gönderici (GB) etiketleri çoğunlukla entegratörden gelir (aşağıda).

### Entegratör ve gönderici etiketleri (GB)

**TR GIB eBelge Company Settings → Entegratör**: şirketin e-belgeyi GİB'e nasıl ilettiği. **GİB Portal** trebelge ile gelir; diğerleri kurulu entegratör uygulamalarıdır (ör. izibiz_erpnext kuruluysa "İzibiz"). Boş bırakılırsa yalnız GİB listesi kullanılır. trebelge entegratörden bağımsızdır; entegratör uygulaması kendini `trebelge_integrators` hook'u ile, değişmeyen bir kimlikle tanıtır (ör. `{"izibiz": "izibiz_erpnext.integrator.Izibiz"}`); listede sınıfın `label` adı görünür, ayarda kimlik saklanır. Uygulama adı `<entegratör>_erpnext`, kimlik entegratörün küçük harfli adıdır. Aynı kimliği iki uygulama tanımlarsa trebelge hata verir. trebelge'nin kendi yöntemi: `gib_portal` (GİB Portal). Entegratör uygulaması bir belgeyi göndermeden önce trebelge'ye `may_send(şirket, belge türü, kimlik, kaynak belge)` ile sorar: o tür Doğrudan Entegrasyonla gidiyorsa ya da seçili Entegratör o değilse göndermez. Böylece bir belge iki yoldan düzenlenmez ve yeni bir entegratör uygulaması bu kuralı kendisi yazmaz. Doğrudan Entegrasyon bir entegratör değildir; ayrı bölümde belge türü başına açılır (aşağıda).

**Entegratör uygulaması yazanlar için:** belgeyi trebelge yapar ve saklar; entegratör uygulaması yalnız taşır. trebelge UBL-TR'yi oluşturur, GİB şeması ve şematronuyla denetler, gönderilen kopyayı arşive alır, **TR GIB Giden e-Belge** / **TR GIB Gelen e-Belge** kaydını (adı ETTN), durumunu ve ERPNext belgesiyle bağını tutar; ERPNext belgelerini de trebelge oluşturur. Entegratör sınıfı (`trebelge.integrators.Integrator`) iki yönde aktarımı uygular: gönderimde `send_invoice(outgoing)` / `send_despatch(outgoing)` / `send_receipt_advice(outgoing)` (numarayı döndürür), `find_invoice` / `find_despatch` (aynı ETTN'li belgeyi zaten aldıysa numarası: yanıtı alınamamış bir denemeden sonra belge ikinci kez gönderilmez), `invoice_status` / `despatch_status` (`Status`: durum, kod, açıklama; e-Arşivde imzalandı mı; GİB'in kayda yazdırdığı değerler, ör. ihracatta GTB referans no; alıcının uygulama yanıtı XML'i verilirse `response_xml`: GTB yanıtındaki gümrük bilgilerini trebelge okur), `cancel_invoice` (e-Arşiv iptali), `email_invoice` (imzalı e-Arşivin e-postası), `signed_xml` ve `document_pdf`; alımda `fetch_incoming`, `refetch_incoming` ve `answer_invoice`, aldığı her XML'i trebelge'ye (`trebelge.received`) verir. `assigns_numbers` (numarayı seri önekinden entegratör verir; vermiyorsa trebelge kuyruğa alırken GİB Portalı kuralıyla verir), `needs_receiver_alias` ve `emails_after_signing` entegratörün farklarını söyler. Gönderilen ya da sorgulanan her kayıt için `trebelge_document_update` hook'u çağrılır (ör. dosyaları klasöre yazmak için).

**Gönderici Etiketlerini Doldur** (arka planda):

1. GİB kullanıcı listesinde (`newUserPkList.xml`) şirketin kaydını okur. Bulduğu etiketler **GİB Listesindeki … Etiketleri** alanlarında salt okunur görünür; gönderici (gb) etiketi varsa **e-Fatura / e-İrsaliye Gönderici Etiketi (GB)** alanına yazılır. Alıcı (pk) etiketi gönderici alanına yazılmaz.
2. Entegratör seçiliyse ve etiket bildiriyorsa ona da sorar; entegratörün etiketi farklıysa onu yazar.

Alandaki etiket hâlâ aktifse korunur; değilse en yeni aktif etiket yazılır; aktif etiket yoksa alan olduğu gibi kalır. Sonuç bir mesajla gösterilir.

### İmza (mali mühür)

Özel entegratörle gönderimde imzayı entegratör atar; şirketin kendi imzası yalnız **GİB Portal** ve **Doğrudan Entegrasyon** yöntemlerinde gerekir (ikisi de Sunucu İmzası kullanır).

**Sunucu İmzası (PKCS#11)** — mali mühür kartı sunucuya takılı okuyucuda ya da bir HSM'de:

1. Kart sürücüsünü (ör. AKİS) sunucuya kurun; Python paketi `python-pkcs11` trebelge ile gelir (`bench setup requirements`).
2. **TR GIB eBelge Company Settings → İmza**: **Sunucu İmzası** işaretleyin, **PKCS#11 Kütüphanesi** alanına sürücünün yolunu (ör. `/usr/lib/libakisp11.so`), **Kart PIN** alanına PIN'i girin; birden çok kart takılıysa **Kart Etiketi**. Kart birkaç yanlış PIN denemesinden sonra kilitlenir: "Kart PIN'i kabul edilmedi" mesajında yeniden denemeden önce PIN'i kontrol edin.
3. **Sunucu İmzasını Dene**: küçük bir test belgesini kartla imzalar, imzayı doğrular ve sertifikanın sahibini, VKN/TCKN'sini, geçerlilik tarihlerini gösterir; sertifikadaki numara şirketin vergi numarasıyla aynı değilse uyarır. PIN hiçbir yere yazılmaz.

İmza GİB'in imzalı örnekleriyle aynı yapıdadır: XAdES-BES, belgeye gömülü (enveloped), SHA-256 özetler, imza zamanı, imzalayan sertifika ve "Tedarikçi" rolüyle. RSA anahtarlı kartlar RSA-SHA256, KamuSM'nin "Sürüm 3" mali mühürleri (eliptik eğri, P-384) ECDSA-SHA384 ile imzalar. Kartta birden çok sertifika varsa imzaya izin veren (anahtar kullanımı: dijital imza) seçilir. AKİS kartlarda kütüphane yolu `/usr/lib/libakisp11.so`'dur.

### GİB Portal (e-Fatura'yı portala kendiniz yüklemek)

Entegratör alanında **GİB Portal** seçilirse onaylanmış bir e-Fatura'da **e-Belge → GİB Portal
Paketi** düğmesi çıkar. Düğme imzalı bir ZIP verir; bu dosya GİB e-Fatura Portalında **Belge
Yükle** ile olduğu gibi yüklenir, sonra **Yüklenmiş Belgeler**'den gönderilir.

- **Seri:** Seriler tablosunda bir e-Fatura serisi; önek ve başlangıç sayacını siz girersiniz.
  GİB Portalı yalnız **FYS** önekini kabul ediyor (hesabınızdaki "Fatura Ön Eki" değil); başka
  önek girilirse uyarı verilir.
- **Numara:** o önek ve yıl için **Fatura No** alanlarındaki en büyük numaranın bir fazlası; ama
  önekin ilk yılında başlangıç sayacından küçük değil (portalda elle verdiğiniz son numaranın bir
  fazlasını girin). Elle ya da başka yoldan verilmiş numaralar
  da sayılır. Her yeni yıl 1'den başlar. Verilen numara faturanın Fatura No alanına yazılır.
- **İmza:** Sunucu İmzası (mali mühür kartı sunucuda) gerekir.
- **TR GIB Giden e-Belge** listesinde Entegratörü `gib_portal` olan bir gönderim kaydı açılır; **ZIP** bu kayda eklenir, imzalı XML ve PDF'i e-Belge Arşivine ve UBL kaydına. Faturaya yalnız PDF eklenir. Düğmeye yeniden basmak aynı dosyayı verir, yeni numara almaz.
- Fatura No'su dolu bir faturaya paket hazırlanmaz (başka yoldan gönderilmiş olabilir).
- **e-Arşiv** faturaları GİB e-Arşiv Portalına XML olarak yüklenemez; orada elle düzenlenir.
- Fatura, imzalanmadan önce GİB XSD ve şematron kurallarıyla denetlenir; hata varsa paket
  hazırlanmaz, numara verilmez.
- **GİB test portalı** yalnız GİB'in test kullanıcılarını tanır (ör. 3333333300); gerçek
  şirketinizle orada deneme yapılamaz ("fatura tarihinde e-fatura kullanıcısı değil").

### Doğrudan Entegrasyon

Ayrı uygulamadadır: `dogrudan_erpnext`.

### Posta kutuları (alıcı etiketi)

GİB bir e-Faturayı ya da e-İrsaliyeyi alıcının **tek bir** posta kutusuna (PK etiketi) teslim eder; bir firmanın birden çok posta kutusu olabilir (şubeler, grup şirketleri, entegratör değişimi).

- Cari kartındaki **e-Belge Posta Kutuları** tablosu, GİB listesindeki **aktif** posta kutularını (kapatılma tarihi olmayanları) belge türüne göre tutar. Satırları yalnız GİB listesi yazar; elle eklenemez, silinemez.
- **Varsayılan**: tek posta kutusu olan türde kendiliğinden işaretlenir. Birden çok varsa müşteride **Sales Manager**, tedarikçide **Purchase Manager** (ya da System Manager) seçer; her tür için bir tane. Varsayılan posta kutusu GİB'de kapatılırsa, tek kalan varsayılan olur; birden çok kalırsa yeniden seçilmesi gerekir (carinin yorumlarına not düşülür).
- **Adres**: bir posta kutusunu carinin adreslerinden birine bağlar (aynı yetkililer seçer). Fatura adresi o olan fatura ve irsaliye o posta kutusuna, diğerleri varsayılana gider. Bir posta kutusu tek adrese, bir adres her belge türünde tek posta kutusuna bağlanır. GİB listesinin güncellenmesi seçimi korur; posta kutusu kapatılırsa carinin yorumlarına not düşülür.
- **e-Belge → GİB Listesinde Ara**: tek bir cariyi listede arar (birkaç saniye, arka planda) ve işaretleri ile posta kutularını günceller; bulunamazsa listenin tarihini söyler. Yeni cari kaydedildiğinde ya da vergi numarası değiştiğinde kendiliğinden çalışır.
- Satış faturası ve alış iadesinde **e-Fatura Posta Kutusu**, irsaliyede **e-İrsaliye Posta Kutusu** alanı fatura adresinin posta kutusuyla, yoksa carinin varsayılanıyla dolar; yalnız carinin aktif posta kutuları seçilebilir. Belge gönderilene kadar değiştirilebilir. Birden çok posta kutusu olup hiçbiri seçili değilse belge yine onaylanır; yalnız gönderim, seçim yapılana kadar durur. Büyük dosyalar (1–2 GB) parça parça okunur; sunucu belleğini doldurmaz.

- **Posta kutusu uyarısı**: alıcının posta kutusuna giden belge (e-Fatura, e-İrsaliye kullanıcısına e-İrsaliye; e-Arşiv, ihracat ve e-Belge gönderimine kapalı belgeler hariç) kaydedilirken, onaylanırken ve entegratöre gönderilirken kırmızı uyarı çıkar:
  - carinin birden çok posta kutusu var, varsayılan seçilmemiş ve belgenin adresine posta kutusu atanmamış: hedef seçilemez. Belge kaydedilir ve onaylanır, ama **Entegratöre Gönder** posta kutusu seçilene kadar durur;
  - carinin birden çok posta kutusu var ve belgenin adresine posta kutusu atanmamış: belge varsayılan posta kutusuna gider (uyarıda yazar). Doğru değilse belgede başka posta kutusu seçin ya da carinin tablosunda adrese posta kutusu atayın;
  - cari GİB'de e-Belge kullanıcısı ama kayıtlı posta kutusu yok: **GİB Listesinde Ara** ile alın.

  Belgede kullanıcının elle seçtiği (doldurulandan farklı) posta kutusu için uyarı çıkmaz.

## Sık görülen mesajlar

| Mesaj (özet) | Neden | Çözüm |
| --- | --- | --- |
| müşteri adresi seçilmemiş | Faturada müşteri adresi yok | Müşteriye adres ekleyip faturada seçin |
| ilçe / CitySubdivisionName boş | Adreste İlçe (County) boş | Adrese ilçeyi girin |
| … birimi bir GİB birim koduna bağlı değil | Birim hiçbir koda bağlı değil | GİB Kod Listeleri → Birim Kodu → koda girin, ERPNext Kayıtları'na birimi ekleyin (ör. C62 → Adet) |
| KDV %0 ama faturanın Vergi Kategorisi bir GİB muafiyet koduna bağlı değil | Faturanın Vergi Kategorisi bir koda bağlı değil | GİB Kod Listeleri → Muafiyet Kodu'nda istisna kodunun (istisna değilse 351'in) ERPNext Kayıtları'na Vergi Kategorisi'ni ekleyin; 351 yalnız kategorinin %0 KDV'li kalemlerine yazılır |
| faturasında KDV satırı yok | Faturada vergi satırı hiç yok | %0 KDV'li şablon ve bir muafiyet koduna bağlı Vergi Kategorisi kullanın |
| Hatalı Posta Kodu (e-İrsaliye) | Teslimat adresinde posta kodu yok | Adrese posta kodunu girin |
| … DriverPerson veya … CarrierParty alanlarından en az birini içermelidir (GİB'in mesajı) | İrsaliyede taşıma bilgisi yok | Şoför + plaka ya da taşıyıcı seçin |
| TCKN (11 hane) veya pasaport numarası girilmemiş | Şoför kaydında kimlik no eksik | Driver → TCKN / Pasaport No |
| … IHRACAT iken … DeliveryTerms / TransportModeCode … (GİB'in mesajı) | İhracat faturasında eksik | Faturada ikisini seçin |
| Kalem …: IHRACKAYITLI fatura tipinde 702 Muafiyet sebebi için GTİP ve Alıcı Satır Kodu bilgisi girilmelidir (GİB'in mesajı) | Kalemde 12 haneli GTİP ya da 11 karakterlik DİİB Satır Kodu yok | GTİP: Item → Customs Tariff Number, sonra yeniden gönderin. Satır kodu: satırda DİİB'i ve **DİİB Satırı**nı seçin (satır DİİB'de yoksa DİİB → Satırlar tablosuna ekleyip Güncelle), sonra yeniden onaylayın. Onaylanmış faturada kod eksikse: İptal → Değiştir (Amend) → Onayla |
| tedarikçi fatura numarası … (alış iadesi) | Asıl alışta Bill No GİB biçiminde değil | Bill No'yu 16 karakterlik e-fatura numarasıyla girin |
| Kart PIN'i kabul edilmedi | Yanlış PIN | PIN'i kontrol edin; birkaç yanlış denemede kart kilitlenir |
| Takılı mali mühür kartı ya da token bulunamadı | Okuyucu ya da kart sunucuda görünmüyor | Kartı takın; okuyucu sürücüsünü ve `pcscd` servisini kontrol edin |
| … e-belge gönderimine kapalı; e-belge olarak gönderilmez | Belgede **e-Belge Gönderimine Kapalı** işaretli ya da belge açılış faturası | Belge başka yoldan gönderildiyse bir şey yapmayın; gönderilmesi gerekiyorsa kutuyu kaldırın |
| Bu faturanın numarası zaten var | Fatura No dolu | Fatura başka yoldan gönderilmiş olabilir; kontrol edin |
| e-Arşiv faturaları GİB Portalına XML olarak yüklenemez | Müşteri e-Fatura kullanıcısı değil | e-Arşiv Portalında elle düzenleyin |
| (GİB Portalı) fatura numarası 'FYS' öneki ile başlamalıdır | Seri öneki FYS değil | e-Fatura serisinin önekini FYS yapın |
| (GİB Portalı) kullanıcı fatura tarihinde e-fatura kullanıcısı değil | Gönderen ya da alıcı o tarihte GİB'de kayıtlı değil (test portalında yalnız test kullanıcıları) | VKN'leri ve fatura tarihini kontrol edin |
| e-Faturayı Doğrudan Entegrasyonla göndermiyor | Ayarda "e-Fatura Doğrudan Entegrasyonla" kapalı | Ayarı açın ya da Entegratörle gönderin |
| Doğrudan Entegrasyon için Sunucu İmzası / Gönderici Etiketi gerekir | Ayarda eksik | Sunucu İmzasını ve e-Fatura GB etiketini girin |
| … carisinin e-Fatura posta kutusu yok | Müşterinin GİB'de e-Fatura posta kutusu kayıtlı değil | e-Belge → GİB Listesinde Ara; e-Fatura kullanıcısı değilse e-Arşiv düzenlenir |
| (Doğrudan) 1163 … daha önce kayıtlı olan bir faturayı içermektedir | Aynı fatura GİB'de zaten var | Faturanın GİB'deki durumunu kontrol edin; yeniden göndermeyin |
| (Posta kutusu) 1177 GEÇERSİZ İMZA / 1150 şematron | Gelen faturanın imzası ya da içeriği hatalı | Gönderen düzeltip yeniden gönderir; zarf bizde Hata olarak kalır |
| (Posta kutusu) 1181 ADRES BULUNAMADI | Zarf, ayardaki PK etiketi ya da VKN ile eşleşmiyor | e-Fatura Posta Kutusu Etiketini ve şirket VKN'sini kontrol edin |
