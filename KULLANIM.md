# trebelge — Kullanım Kılavuzu

trebelge, ERPNext belgelerini GİB'in UBL-TR XML'ine çevirir, GİB XSD ve şematron kurallarıyla denetler ve gelen e-belgeleri okur. Entegratörden bağımsızdır ve tek başına hiçbir şey göndermez. Gönderim ya bir entegratör uygulamasıyla (ör. izibiz_erpnext) yapılır ya da **GİB Portal** yöntemiyle: trebelge imzalı paketi hazırlar, siz GİB'in e-Fatura Portalına yüklersiniz. e-Fatura **Doğrudan Entegrasyon**la da GİB'e trebelge'den gönderilebilir (aşağıda).

**Menü:** Uygulamalar ekranında **e-Belge**; solda e-Belge ayarları, satış/alış faturaları, irsaliyeler, cariler ve GİB kod listeleri. Entegratör uygulamaları (ör. İzibiz) kendi menülerini e-Belge'nin sol şeridine ekler.

## Kurulum

trebelge, trtaxoffices'i gerektirir (şirket, müşteri ve tedarikçideki vergi dairesi alanı); kurulurken yoksa onu da kurar.

1. `bench --site <site> backup`
2. `bench --site <site> install-app trebelge`
3. `bench restart`

Kurulum GİB kod listelerini (muafiyet, tevkifat, birim, taşıma şekli, senaryo, fatura tipi) resmi adlarıyla yükler. Yalnızca alan ekler; standart formların görünümünü değiştirmez.

## Ana veriler

Bir belge ancak bu veriler tamsa GİB kurallarından geçer; eksik olanı **XML Önizle** adıyla söyler.

| Veri | Nerede | Kural |
| --- | --- | --- |
| Şirket adresi | Address (şirkete bağlı, faturada seçili olan) | İlçe (County) dolu olmalı |
| Şirket vergi dairesi | Company → Vergi Dairesi | İhracat faturası için zorunlu |
| Müşteri adresi | Faturada seçili müşteri adresi | Her e-faturada zorunlu |
| Teslimat adresi posta kodu | İrsaliyede seçili teslimat adresi → Postal Code | e-İrsaliyede GİB zorunlu |
| Birim kodu | UOM → Common Code | Her satır biriminde UN/ECE kodu: Adet C62, Kg KGM, Metre MTR, Saat HUR, parti/şarj 5B |
| Vergi numarası | Customer / Supplier → Tax ID | Belgenin alıcısı ve göndericisi için |
| e-Fatura / e-İrsaliye işareti | Customer / Supplier → eFatura kullanıcısı, eIrsaliye kullanıcısı | Senaryoyu belirler; GİB listesinden otomatik dolar |
| Şoför | Driver → Ad Soyad, TCKN / Pasaport No | e-İrsaliyede şoför ya da taşıyıcıdan biri gerekir |
| Taşıyıcı | Supplier, "Is Transporter" işaretli; vergi numarası ve adresi dolu | Şoför yerine kullanılabilir |
| GTİP | Item → Customs Tariff Number | İhracatta 12 hane |

### Kalem vergi şablonları ve GİB kodları

KDV oranı ve GİB kodları Item Tax Template üzerinde tutulur. Fatura tipi (SATIS, ISTISNA, IHRACKAYITLI, TEVKIFAT, IADE) şablonlardaki kodlardan otomatik belirlenir.

- **GİB Muafiyet Kodu**: istisna ya da özel durum kodu. Örnekler: 701 ihraç kayıtlı satış, 702 DİİB / geçici kabul kapsamında ihraç kayıtlı, 301 mal ihracatı, 351 istisna olmayan diğer.
- **GİB Tevkifat Kodu**: tevkifat kodu ve oranı, ör. 603-70. Şablonda KDV satırının yanında, tevkif edilen kısmı eksi oranla geri alan bir satır bulunur (ör. +20 ve -14).
- **GİB Alış Şablonu**: gelen e-faturadan alış faturası taslaklaştırılırken seçilecek alış şablonlarını işaretler.
- İhraç kayıtlı şablon KDV'yi hesaplar ve tecil hesabına eksi oranla geri alır (+20 / -20); e-faturada KDV kod 701 ile görünür, ödenecek tutar KDV'siz olur.
- Bir faturadaki tüm kalemler aynı tür kod taşımalıdır; bir fatura tek tipte olur.

İhracat faturasında ayrıca faturada Teslim Şekli (Incoterm) ve GİB Taşıma Şekli seçilir. 702 kodlu satırda kalemin **DİİB Satır Kodu** (11 karakter) ve GTİP'i girilir.

## e-Belge serileri

**TR GIB eBelge Company Settings → Seriler** (şirket başına): her belge türü (e-Fatura, e-Arşiv, e-İrsaliye, İrsaliye Yanıtı) için bir ya da daha çok seri tanımlanır:

| Alan | Ne girilir |
| --- | --- |
| Seri Öneki | 3 karakter (büyük harf/rakam); her önek yalnız bir seride. e-Fatura ve e-Arşiv ayrı seri kullanmalıdır |
| Başlangıç Sayacı | Serinin ilk sıra numarası; entegratör portalındaki sayaçla aynı. Numarayı entegratör verir; bu sayacın altında bir numara gelirse belgeye uyarı düşülür. GİB Portal yönteminde numarayı trebelge verir (aşağıda) |
| Şablon (XSLT) | Serinin görsel şablonu (en fazla 1 MB, görseller 60 KB); boşsa GİB'in standart şablonu |
| Varsayılan | Her türde bir seri; ilk satır kendiliğinden varsayılan olur |

Satış faturası, alış iadesi ve irsaliyedeki **e-Belge Serisi** alanı boşsa belgenin türünün (müşteri e-Fatura kullanıcısıysa e-Fatura, değilse e-Arşiv; irsaliyede e-İrsaliye) varsayılan serisi kullanılır; yalnız o türlerin serileri seçilebilir, belge gönderilene kadar değiştirilebilir.

**e-Belge → PDF Önizle** (irsaliyede **e-İrsaliye → PDF Önizle**): belge, gönderilecek XML'iyle ve serisinin şablonuyla PDF olarak açılır. Hiçbir şey kaydedilmez ya da gönderilmez; numara serinin öneki, yıl ve başlangıç sayacıdır ve "ÖNİZLEME" olarak işaretlidir.

## XML Önizle

Onaylanmış satış faturasında **e-Belge → XML Önizle**, irsaliyede **e-İrsaliye → XML Önizle**: belgenin GİB XML'ini oluşturur, XSD ve şematronla denetler, hiçbir şey kaydetmez. "GİB XSD ve şematron doğrulamasından geçti" yazıyorsa belge gönderilebilir; yazmıyorsa eksik veri adıyla listelenir. Numara geçici bir taslak numaradır; gerçek numarayı entegratör verir.

### Senaryo nasıl seçilir

| Durum | Senaryo |
| --- | --- |
| Müşteri e-Fatura kullanıcısı | TICARIFATURA |
| Müşteri e-Fatura kullanıcısı, iade faturası | TEMELFATURA |
| Müşteri e-Fatura kullanıcısı değil | EARSIVFATURA |
| Mal ihracatı (muafiyet kodu 301) | IHRACAT; alıcı Ticaret Bakanlığı (GTB) |
| İrsaliye | TEMELIRSALIYE |

### Özel durumlar

- **İade**: ERPNext'in iade (Return) faturası IADE tipinde yazılır; iade edilen faturanın e-belge numarası gerekir.
- **İhraç kayıtlı (701, 702)**: KDV hesaplanır ama tahsil edilmez; e-faturada KDV kodla görünür, ödenecek tutar KDV'sizdir.
- **İhracat (301)**: Incoterm, GİB taşıma şekli, şirket vergi dairesi ve 12 haneli GTİP gerekir.
- **Tevkifat**: şablondaki tevkifat koduyla TEVKIFAT tipinde yazılır; tevkif edilen KDV ayrı gösterilir, ödenecek tutar ondan arındırılır.
- **Bedelsiz mal**: net tutarı 0 olan ve başka kodu olmayan KDV satırına GİB kodu 351 ("KDV - İstisna Olmayan Diğer") otomatik yazılır; fatura SATIS kalır.
- **Tutar olarak girilen KDV**: KDV satırı "Actual" ise ERPNext'in satırlara dağıttığı tutar olduğu gibi yazılır; oran, tutarın satır net tutarına bölümüdür.
- **İndirim**: satır indirimi ve fatura altı indirim, satırda indirim (AllowanceCharge) olarak görünür; birim fiyat liste fiyatıdır.
- **Yazıyla tutar**: e-belge notunda ödenecek tutar yazıyla, şirket dilinde yer alır. Türkçede resmi biçimdedir: "Yalnız Kırküçbindörtyüzyirmibeş TL Seksen Kuruş" (rakamlar bitişik, büyük İ/I Türkçe kurala göre; dövizde "Yalnız Binikiyüzdoksaniki EUR Kırk Cent"). ERPNext'in belgelerdeki yazıyla tutarı (In Words) da "Yalnız" ile başlar.
- **Döviz**: fatura dövizinde yazılır; satır KDV'lerinin toplamı her zaman başlığa eşittir.
- **Notlar**: e-belge notları yazıyla tutar ve Açıklama (Remarks) alanıdır. Başka bir uygulama `trebelge_invoice_notes` kancasıyla notları kendisi oluşturabilir (ör. kur, vade, banka hesapları).
- **e-Arşiv gönderim şekli**: alıcının e-postası veya cep telefonu varsa ELEKTRONIK, yoksa KAGIT yazılır (kağıt çıktı imzalanıp teslim edilir). E-posta şu sırayla alınır: fatura adresinin e-postası (faturadaki adres, yoksa carinin varsayılan fatura adresi), carinin varsayılan e-postası, faturadaki kişinin e-postası.
- **Alış iadesi**: alış faturasından yapılan iade (Debit Note) tedarikçiye IADE (tevkifatlıysa TEVKIFATIADE) faturası olarak yazılır. Asıl alışta tedarikçinin fatura numarası (Bill No, GİB biçiminde 16 karakter) ve tarihi, iade belgesinde tedarikçi adresi gerekir.

### e-İrsaliye

- **İrsaliye (Delivery Note)**: teslimat adresi (posta kodu dolu), şoför + araç plakası ya da taşıyıcı gerekir. İsimsiz kişiye sevkte irsaliyede alıcı kişi (Contact) seçilir.
- **Sıcak satış (Stock Entry)**: alıcısı sevk anında bilinmeyen mal araca yüklenirken Material Transfer tipinde stok hareketi yapılır; kaynak ve hedef depo adresi, Şoför ve Araç Plakası alanları dolu olmalıdır. İrsaliye "Muhtelif Müşteriler" (VKN 5555555555) adına yazılır.

## Görsel şablonlar

Her serinin şablonu **TR GIB eBelge Company Settings → Seriler** tablosunda seçilir; boş bırakılırsa GİB'in standart şablonu kullanılır (`trebelge/gib/xslt/fatura.xslt`, `irsaliye.xslt`). Bir şablon en çok 1 MB, içindeki her görsel en çok 60 KB olabilir.

Görünüm (PDF Önizle, gelen belgenin görünümü) şu sırayla üretilir: belgenin şablonu; şablon yoksa ya da hata verirse GİB'in standart şablonu (belgede not düşülür); GİB şablonu olmayan irsaliye yanıtında özet tablo. Şablonlar dosya ve ağ erişimi kapalı olarak çalıştırılır.

## Gelen belgeler

trebelge gelen e-fatura, e-irsaliye ve irsaliye yanıtı XML'ini okuyup UBL TR kayıtlarına yazar. Entegratör uygulaması bunlardan taslak ERPNext belgeleri oluşturur:

- **Kalem eşleştirme**: satır yalnız kod birebir tutuyorsa ERPNext kalemine bağlanır (kalemin tedarikçi parça numarası = gönderenin kodu, ya da gönderenin yazdığı alıcı kodu = ERPNext kalem kodu). Diğer satırlarda kalemi kullanıcı seçer; her satırda salt okunur **e-Belge Kalemi**, **e-Belge Miktarı**, **e-Belge Birimi** ve **e-Belge Birim Fiyatı** gönderenin yazdığını gösterir. Kalem seçilince e-belgedeki fiyat ve miktar geri yazılır; kaydederken e-belgeden farklı satırlar uyarılır (engellenmez).
- **Alış faturası**: tedarikçi fatura no ve tarihi e-faturadan gelir; vade, e-faturada vade tarihi varsa odur, yoksa tedarikçinin ödeme koşulu fatura tarihinden sayılır (geç gelen fatura reddedilmez). Satır, kalemin **Item Supplier** parça numarası faturadaki satıcı kalem koduna eşitse o kaleme bağlanır; eşleşmeyen satır açıklama satırı olarak şirketin varsayılan gider hesabına yazılır. KDV, tevkifat ve muafiyet "GİB Alış Şablonu" işaretli şablonlardan oran ve koda göre seçilir.
- **Satış iadesi** (gelen IADE / TEVKIFATIADE): müşterinin iade faturası, iade ettiği faturaya karşı taslak satış iadesi olur. Satırlar sırayla eşleştirilir: alıcı kalem kodu = kalem kodu; satıcı kalem kodu = müşterinin kalem kodu (Item → Customer Items); satıcı kalem kodu = kalem kodu; kalem adı.
- **Alış irsaliyesi**: gelen e-irsaliyeden, teslim alınan ve reddedilen miktarlarla.

Tüm ERPNext belgeleri taslak olarak oluşur; kontrol edip onaylayan kullanıcıdır.

Gelen belgenin görünümü gönderenin belgeye gömdüğü şablonla (XSLT) üretilir; şablon yoksa ya da uygulanamazsa GİB'in standart şablonu kullanılır (irsaliye yanıtında GİB şablonu olmadığından özet tablo). Dışarıdan gelen şablonlar dosya ve ağ erişimi kapalı olarak çalıştırılır. Her görünümde (önizleme, gelen belge) şablon hata verirse GİB'in standart şablonu kullanılır ve belgede not düşülür.

## e-Belge kullanıcıları (GİB listesi dosyası)

Müşteri ve tedarikçilerdeki **eFatura kullanıcısı** ve **eIrsaliye kullanıcısı** işaretleri GİB kullanıcı listesinden güncellenir:

1. GİB portalından indirilen listeyi `private/files/KullaniciListesiXml/` klasörüne `newUserPkList.xml` ya da `newUserPkList.zip` olarak koyun.
2. Her gece 02:38'de liste arka planda okunur; elle başlatmak için **TR GIB eBelge Company Settings → Initiate eBelge Parties**. Dosya yoksa iş atlanır. Bitiş zamanı **Last Run** alanına yazılır.

Yalnız vergi numarası dolu, aktif cariler değişir.

**TR GIB eBelge Company Settings → GİB Listesinde Firmamız**: şirketin kendi kaydını listede arar ve gösterir: GİB'deki unvan, tür, hesap türü, ilk kayıt tarihi ve açılış/kapanış tarihleriyle tüm posta kutuları (kapanmış olanlar dahil). Entegratör değişiminde hangi posta kutusunun hangi entegratörde olduğunu görmek için kullanılır. GİB listesi yalnız posta kutularını (PK) içerir; gönderici birim (GB) etiketleri GİB'in ayrı gönderici listesindedir (aşağıda).

### Entegratör ve gönderici etiketleri (GB)

**TR GIB eBelge Company Settings → Entegratör**: şirketin e-belgeyi GİB'e nasıl ilettiği. **GİB Portal** trebelge ile gelir; diğerleri kurulu entegratör uygulamalarıdır (ör. izibiz_erpnext kuruluysa "İzibiz"). Boş bırakılırsa yalnız GİB dosyaları kullanılır. trebelge entegratörden bağımsızdır; entegratör uygulaması kendini `trebelge_integrators` hook'u ile, değişmeyen bir kimlikle tanıtır (ör. `{"izibiz": "izibiz_erpnext.integrator.Izibiz"}`); listede sınıfın `label` adı görünür, ayarda kimlik saklanır. Uygulama adı `<entegratör>_erpnext`, kimlik entegratörün küçük harfli adıdır. Aynı kimliği iki uygulama tanımlarsa trebelge hata verir. trebelge'nin kendi yöntemi: `gib_portal` (GİB Portal). Entegratör uygulaması bir belgeyi göndermeden önce trebelge'ye `may_send(şirket, belge türü, kimlik, kaynak belge)` ile sorar: o tür Doğrudan Entegrasyonla gidiyorsa ya da seçili Entegratör o değilse göndermez. Böylece bir belge iki yoldan düzenlenmez ve yeni bir entegratör uygulaması bu kuralı kendisi yazmaz. Doğrudan Entegrasyon bir entegratör değildir; ayrı bölümde belge türü başına açılır (aşağıda).

**Ortak gönderim (entegratör uygulaması yazanlar için):** satış faturasını e-Fatura / e-Arşiv olarak göndermenin akışı trebelge'dedir (`trebelge.sending`): kuyruk, GİB şeması ve şematronuyla denetlenmiş UBL-TR, **TR GIB Giden e-Belge** kaydı, numaranın Fatura No'ya yazılması ve durum takibi. Entegratör sınıfı yalnız web servisini verir: `send_invoice(outgoing)` (numarayı döndürür), `find_invoice(outgoing)` (aynı ETTN'li faturayı zaten aldıysa numarası; yanıtı alınamamış bir denemeden sonra, faturayı ikinci kez göndermemek için sorulur) ve `invoice_status(belge türü, ETTN)`. Entegratör numarayı kendisi veriyorsa (`assigns_numbers = True`) seri önekini alır; vermiyorsa numarayı trebelge kuyruğa alırken GİB Portalındaki kuralla verir. GİB'de hata alan fatura aynı numara ve ETTN ile yeniden gönderilir. İzibiz ve Doğrudan Entegrasyon şimdilik kendi akışlarını kullanır; bu akışa sonraki adımlarda taşınacaklar. Seçili Entegratör web servisle gönderiyorsa onaylı satış faturasında **e-Belge → Entegratöre Gönder** düğmesi çıkar; kayıtlar menüde "Entegratör Gönderimleri" altındadır.

**Gönderici Etiketlerini Doldur** (arka planda):

1. GİB gönderici listesini (`newUserGbList.xml` ya da `.zip`, alıcı listesiyle aynı klasörde) okur ve şirketin aktif GB etiketlerini **e-Fatura Gönderici Etiketi (GB)** ve **e-İrsaliye Gönderici Etiketi (GB)** alanlarına yazar.
2. Entegratör seçiliyse entegratöre de sorar; entegratörün aktif etiketi farklıysa onu yazar, aynıysa dokunmaz.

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
- **ZIP** faturaya eklenir; düğmeye yeniden basmak aynı dosyayı verir, yeni numara almaz.
- Fatura No'su dolu bir faturaya paket hazırlanmaz (başka yoldan gönderilmiş olabilir).
- **e-Arşiv** faturaları GİB e-Arşiv Portalına XML olarak yüklenemez; orada elle düzenlenir.
- Fatura, imzalanmadan önce GİB XSD ve şematron kurallarıyla denetlenir; hata varsa paket
  hazırlanmaz, numara verilmez.
- **GİB test portalı** yalnız GİB'in test kullanıcılarını tanır (ör. 3333333300); gerçek
  şirketinizle orada deneme yapılamaz ("fatura tarihinde e-fatura kullanıcısı değil").

### Doğrudan Entegrasyon (e-Fatura'yı GİB'e kendiniz göndermek)

Entegratör seçimi değildir: **TR GIB eBelge Company Settings → Doğrudan Entegrasyon** bölümünde
belge türü başına açılır. Açılan tür GİB'e trebelge'den gider; diğerleri seçili Entegratörle
gitmeye devam eder (ör. e-Fatura doğrudan, e-Arşiv İzibiz ile). e-Fatura gönderilir ve alınır
(posta kutusu, aşağıda); KABUL/RED her iki yönde çalışır. İrsaliyeden (Delivery Note) e-İrsaliye de
doğrudan gönderilir ve alınır; İrsaliye Yanıtı her iki yönde çalışır.

- **Ön koşullar (GİB):** GİB'e Doğrudan Entegrasyon başvurusu (BİS Raporu, Test Tanım Formu),
  sabit Türkiye IP'si, güvenilir SSL sertifikası; GİB yalnız formda bildirilen IP'den gelen
  çağrıyı kabul eder. Test bitince Canlı Tanım Formu (canlı IP test IP'sinden farklı olmalı).
- **Ayarlar:** "e-Fatura Doğrudan Entegrasyonla" ve **GİB Ortamı** (Test / Canlı). Sunucu İmzası,
  e-Fatura Gönderici Etiketi (GB) ve e-Fatura Posta Kutusu Etiketi (PK) dolu olmalı.
- **Gönderim:** onaylanmış bir e-Fatura'da **e-Belge → GİB'e Doğrudan Gönder**. Fatura ilk kez
  gönderilirken numarasını (GİB Portal'daki kuralla, seriden) ve ETTN'sini alır; numara Fatura No
  alanına yazılır. Fatura arka planda GİB XSD ve şematronla denetlenir, mali mühürle imzalanır,
  zarfa konur ve GİB'e iletilir. İmzalı XML gönderim kaydına eklenir.
- **Takip:** **TR GIB Dogrudan Gonderim** listesi; her faturanın durumu ve GİB durum kodu. Durum
  10 dakikada bir GİB'den sorulur: **1300** → Tamamlandı; GİB hata kodu (11xx, 1215, 1230) →
  Hata. Hatalı fatura düğmeyle **aynı numara ve ETTN** ile yeni bir zarfta yeniden gönderilir.
- Yanıtı kaybolan bir gönderim yeniden denendiğinde GİB zarfı tanırsa (2001) fatura ikinci kez
  gönderilmez, takip edilir.
- e-Fatura doğrudan gönderilirken GİB Portal paketi hazırlanmaz.
- **Posta kutusu (alma):** GİB'e Tanım Formunda bildirilecek adres
  `https://<site>/api/method/trebelge.postbox.efatura`. Yalnız GİB'in IP'leri çağırabilir: site
  ayarına `"trebelge_gib_ips": ["<GİB IP'si ya da ağı>", …]` yazılır (boşsa her çağrı reddedilir;
  değiştirdikten sonra web sunucusunu yeniden başlatın). Ters vekil sunucu (nginx) arkasında
  `X-Forwarded-For` başlığını vekil sunucu yazmalıdır, dışarıdan geleni değil.
- **Gelen zarflar:** **TR GIB Gelen Zarf** listesi. GİB'in teslim ettiği her zarf saklanır ve
  arka planda denetlenir: zarf ve GİB şeması, her faturanın imzası (GİB imzayı denetlemez),
  şematron, alıcının posta kutusu etiketi ile VKN'si. Geçen faturalar UBL TR Invoice olarak
  kaydedilir. GİB'e sistem yanıtı gider: **1200** ya da hata kodu (ör. 1177 geçersiz imza, 1181
  adres bulunamadı); tek bir hatalı fatura bütün zarfı geçersiz kılar. Yanıt iletilemezse 10
  dakikada bir yeniden denenir.
- Gönderdiğimiz faturalara alıcıdan gelen sistem yanıtı (1200) kaydı **Tamamlandı** yapar.
- **Alıcının yanıtı (KABUL / RED):** ticari faturaya alıcının uygulama yanıtı gönderici birimimize
  (GB) gelir. İmzası ve şematronu denetlenir; yalnız faturayı gönderdiğimiz müşterinin (VKN)
  yanıtı ve faturaya gelen **ilk** yanıt geçerlidir. **TR GIB Dogrudan Gonderim** kaydında **Yanıt**,
  açıklaması ve zamanı görünür; yanıt belgesi kayda eklenir. Gönderim durumu değişmez.
- **e-İrsaliye:** ayarlarda "e-İrsaliye Doğrudan Entegrasyonla" seçilir; e-İrsaliye Gönderici
  Etiketi (GB) ve e-İrsaliye Posta Kutusu Etiketi (PK) dolu olmalı. Onaylı irsaliyede
  **e-İrsaliye → GİB'e Doğrudan Gönder**: numara serinin sırasıyla **İrsaliye No** alanına yazılır,
  imzalanıp aynı zarf ve web servisiyle gönderilir; durum aynı **TR GIB Dogrudan Gonderim**
  listesinde izlenir. e-İrsaliye kullanıcısı olmayan müşteriye giden irsaliye GİB'in sanal
  alıcısına gider. Stok Hareketinden düzenlenen e-İrsaliye Entegratörle gider; iade irsaliyesi
  e-İrsaliye olarak gönderilmez.
- **Gelen e-İrsaliye:** e-İrsaliye posta kutusuna (PK) gelen irsaliye denetlenip **TR GIB Gelen
  Irsaliye** listesine (menüde "Gelen Doğrudan İrsaliyeler") düşer; satırlar tamamı kabul edilmiş
  olarak gelir. Satırlarda kabul / eksik / red / fazla miktarları girip **İrsaliye Yanıtı Gönder**:
  yanıt **İrsaliye Yanıtı** serisinden numaralanır, imzalanıp PK'mızdan gönderenin GB etiketine
  gider. Süre fiili sevk tarihinden itibaren **7 gün**dür. Gönderilemezse ya da GİB zarfı
  reddederse irsaliye yeniden **Alındı** olur; aynı numara ve ETTN ile tekrar gönderilir.
  **Alış İrsaliyesi Taslağı** satırlardaki kalem ve miktarlarla taslak alış irsaliyesi oluşturur
  (reddedilen miktar varsa red deposu sorulur).
- **Müşterinin İrsaliye Yanıtı:** gönderdiğimiz e-İrsaliyeye müşterinin yanıtı GB'mize gelir;
  **TR GIB Dogrudan Gonderim** kaydında **Yanıt** (KABUL, RED ya da KISMİ KABUL) ve toplam
  miktarlar görünür, yanıt belgesi kayda eklenir. İlk yanıt geçerlidir.
- **e-Arşiv:** ayarlarda "e-Arşiv Doğrudan Entegrasyonla" seçilir (Sunucu İmzası gerekir). Onaylı
  e-Arşiv faturada **e-Belge → GİB'e Doğrudan Gönder**: fatura e-Arşiv serisinin sırasıyla
  numaralanır, imzalanır ve kayda eklenir; durum **Düzenlendi** olur (GİB'e gönderilmez). Alıcının
  e-postası varsa (gönderim şekli ELEKTRONİK) imzalı XML ve PDF arka planda e-postayla gider; kayıtta
  **E-posta Gönderildi** görünür. Her gece 00:15'te, biten günlerin düzenlenmiş e-Arşiv faturaları
  için şirket ve gün başına bir **TR GIB e-Arsiv Raporu** (menüde "e-Arşiv Raporları") hazırlanır:
  GİB'in e-Arşiv raporu XML'i, GİB şemasıyla denetlenip rapora eklenir. Raporda her faturanın
  imzalı XML'inin adresi (faturaUrl) yer alır; GİB bu adresten faturayı indirebilir, bu yüzden site
  internetten erişilebilir olmalıdır. Rapor mali mühürle ve zaman damgasıyla imzalanır: ayarlarda
  **Zaman Damgası** bölümüne servisin adresi (RFC 3161) ve, istiyorsa, kullanıcı adı ile şifresi
  girilir. Mali mühür şirketin VKN'sine ait olmalıdır. İmza GİB'in istediği arşiv imzasıdır
  (XAdES-A): mühürün sertifika zinciri ve güncel iptal listeleri (CRL) sertifikadaki adreslerden
  alınıp imzaya eklenir, üstüne ikinci bir zaman damgası basılır; sunucu bu adreslere
  erişebilmelidir. Mühür iptal edilmişse rapor imzalanmaz. Hazırlanan rapor 10 dakika içinde GİB'in
  e-Arşiv servisine gönderilir (istek de aynı mali mühürle imzalanır; ortam ayarlardaki **GİB
  Ortamı**) ve durumu 10 dakikada bir sorulur: GİB işleyince rapor ve faturaları **Tamamlandı**
  olur. GİB raporu reddederse rapor **Hata** olur, hata kodu ve açıklaması raporda görünür;
  faturaları bir sonraki gecenin raporuna girer. GİB'e ulaşılamazsa gönderim tekrar denenir.
  **İptal:** düzenlenmiş e-Arşiv faturanın satış faturası ERPNext'te iptal edilince kayda **İptal
  Tarihi** yazılır; fatura, iptal gününün raporunda "faturaIptal" olarak bildirilir (aynı gün
  düzenlenip iptal edilen fatura aynı raporda hem düzenlenmiş hem iptal olarak yer alır). Kayıtta
  **İptal Raporu**, raporda **İptal Sayısı** görünür. Henüz düzenlenmemiş (kuyruktaki) faturanın
  iptali bildirilmez. Şimdilik yalnız GİB test ortamı tanımlıdır (canlı adresi GİB izin verince
  eklenir); o zamana kadar canlıda açmayın.
- **Gelen faturalar:** posta kutusundan geçen her fatura **TR GIB Gelen Fatura** listesine
  (menüde "Gelen Doğrudan Faturalar") düşer. **Alış Faturası Taslağı** düğmesi, gönderenin VKN'sine
  sahip tedarikçiyle taslak alış faturası oluşturur.
- **Yanıtımız (KABUL / RED):** ticari faturada **Yanıt → Kabul Et / Reddet** (red için gerekçe
  zorunlu). Yanıt faturanın alınmasından sonra **8 gün** içinde verilir; Sunucu İmzası ile
  imzalanıp posta kutumuzdan (PK) gönderenin GB etiketine gönderilir. Gönderilemezse ya da GİB
  zarfı reddederse fatura yeniden **Alındı** olur ve hata **Yanıt Hatası** alanında görünür.

### Posta kutuları (alıcı etiketi)

GİB bir e-Faturayı ya da e-İrsaliyeyi alıcının **tek bir** posta kutusuna (PK etiketi) teslim eder; bir firmanın birden çok posta kutusu olabilir (şubeler, grup şirketleri, entegratör değişimi).

- Cari kartındaki **e-Belge Posta Kutuları** tablosu, GİB listesindeki **aktif** posta kutularını (kapatılma tarihi olmayanları) belge türüne göre tutar. Satırları yalnız GİB listesi yazar; elle eklenemez, silinemez.
- **Varsayılan**: tek posta kutusu olan türde kendiliğinden işaretlenir. Birden çok varsa müşteride **Sales Manager**, tedarikçide **Purchase Manager** (ya da System Manager) seçer; her tür için bir tane. Varsayılan posta kutusu GİB'de kapatılırsa, tek kalan varsayılan olur; birden çok kalırsa yeniden seçilmesi gerekir (carinin yorumlarına not düşülür).
- **e-Belge → GİB Listesinde Ara**: tek bir cariyi listede arar (birkaç saniye, arka planda) ve işaretleri ile posta kutularını günceller; bulunamazsa listenin tarihini söyler. Yeni cari kaydedildiğinde ya da vergi numarası değiştiğinde kendiliğinden çalışır.
- Satış faturası ve alış iadesinde **e-Fatura Posta Kutusu**, irsaliyede **e-İrsaliye Posta Kutusu** alanı carinin varsayılanıyla dolar; yalnız carinin aktif posta kutuları seçilebilir. Belge gönderilene kadar değiştirilebilir. Birden çok posta kutusu olup hiçbiri seçili değilse belge yine onaylanır; yalnız gönderim, seçim yapılana kadar durur. Büyük dosyalar (1–2 GB) parça parça okunur; sunucu belleğini doldurmaz.

## Sık görülen mesajlar

| Mesaj (özet) | Neden | Çözüm |
| --- | --- | --- |
| müşteri adresi seçilmemiş | Faturada müşteri adresi yok | Müşteriye adres ekleyip faturada seçin |
| ilçe / CitySubdivisionName boş | Adreste İlçe (County) boş | Adrese ilçeyi girin |
| … biriminin UN/ECE kodu (Common Code) girilmemiş | Birimde GİB kodu yok | UOM → Common Code (ör. Adet C62) |
| KDV %0 ama kalem vergi şablonunda GİB muafiyet kodu seçilmemiş | %0 KDV'li şablonda kod yok | Şablona istisna kodunu, istisna değilse 351'i seçin |
| faturasında KDV satırı yok | Faturada vergi satırı hiç yok | %0 KDV ve GİB muafiyet kodlu şablon kullanın |
| Hatalı Posta Kodu (e-İrsaliye) | Teslimat adresinde posta kodu yok | Adrese posta kodunu girin |
| taşıyıcı (Transporter) veya şoför (Driver) ister | İrsaliyede taşıma bilgisi yok | Şoför + plaka ya da taşıyıcı seçin |
| TCKN (11 hane) veya pasaport numarası girilmemiş | Şoför kaydında kimlik no eksik | Driver → TCKN / Pasaport No |
| teslim şekli (Incoterm) / GİB taşıma şekli seçilmeli | İhracat faturasında eksik | Faturada ikisini seçin |
| GTİP … 12 haneli olarak girilmemiş | Kalemde GTİP eksik | Item → Customs Tariff Number |
| tedarikçi fatura numarası … (alış iadesi) | Asıl alışta Bill No GİB biçiminde değil | Bill No'yu 16 karakterlik e-fatura numarasıyla girin |
| Kart PIN'i kabul edilmedi | Yanlış PIN | PIN'i kontrol edin; birkaç yanlış denemede kart kilitlenir |
| Takılı mali mühür kartı ya da token bulunamadı | Okuyucu ya da kart sunucuda görünmüyor | Kartı takın; okuyucu sürücüsünü ve `pcscd` servisini kontrol edin |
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
