# e-Belge Ayarları ve Etkileri

Her ayar için: nerede olduğu, değiştirince ne olduğu ve boş bırakılırsa ne kullanıldığı. Diğer sayfalar: [Kullanım](/kilavuz/e-belge) · [Alan eşlemeleri](/kilavuz/e-belge-eslemeler)

**Genel kural:** ayar değişikliği yalnız bundan sonra gönderilecek ya da oluşturulacak belgeleri etkiler. Gönderilmiş belgeler değişmez.

## Şirket ayarları (TR GIB eBelge Company Settings)

Yalnız System Manager değiştirebilir.

| Ayar | Değiştirince ne olur | Boşsa |
| --- | --- | --- |
| **Entegratör** | Belgelerin hangi yoldan gideceğini belirler. Başka bir yöntem seçilirse önceki entegratör **gönderimi hemen bırakır**; gelen belgeleri almayı ve eski belgelerin durumunu sormayı sürdürür | Hiçbir entegratör belge göndermez |
| **e-Fatura / e-İrsaliye Gönderici Etiketi (GB)** | Belgenin GİB'de hangi gönderici adresinden çıktığını belirler. Yanlış etiketle belge reddedilir; **Gönderici Etiketlerini Doldur** düğmesi doğrusunu yazar | Belge, entegratörün kendi varsayılanına bırakılır; doldurmanız önerilir |
| GİB Listesindeki … Etiketleri | Yalnız bilgi; değiştirilemez | — |
| **Sunucu İmzası**, PKCS#11 Kütüphanesi, Kart Etiketi, Kart PIN | Yalnız GİB Portal ve Doğrudan Entegrasyon'da kullanılır. **Yanlış PIN birkaç denemede kartı kilitler** | Özel entegratörle gönderimde gerekmez |
| **Initiate eBelge Parties** (düğme) | Bütün carilerin e-Fatura / e-İrsaliye işaretlerini ve posta kutularını GİB listesinden yeniler; arka planda çalışır | Her gece kendiliğinden çalışır |
| **Alış Vergi Kategorisi** (Gelen e-Fatura) | Gelen e-faturadan oluşturulan alış faturasının vergi kategorisi, tedarikçinin kendi kategorisi yoksa; ERPNext kalemlerin vergi şablonunu buna göre seçer. Listede e-Belge Yönü Alış olanlar çıkar | Tedarikçinin kategorisi; o da yoksa kategorisiz taslak, şablon yalnız vergilerin uyduğu tek şablondan önerilir |
| **Aracı Kurum**, **Aracı Kurum Posta Kutusu** (Yolcu Beraberi) | YOLCUBERABERFATURA'da KDV iadesini yapan aracı kurum: tedarikçinin vergi numarası ve varsayılan adresi ile posta kutusu etiketi e-Belgeye yazılır | Yolcu beraberi fatura gönderilemez |
| UBL Versiyon / Özelleştirme Numarası | Gönderilen belgeyi etkilemez | — |

### Seriler tablosu

| Ayar | Değiştirince ne olur | Boşsa |
| --- | --- | --- |
| **Seri Öneki** | Sonraki belgelerin numarası bu 3 karakterle başlar. Önek entegratörün portalında da tanımlı olmalıdır, yoksa gönderim hata alır. **Eski öneki silmek** o seriyi seçmiş, henüz gönderilmemiş belgeleri durdurur | Zorunlu |
| **Başlangıç Sayacı** | Entegratörle: yalnız denetimdir, altında numara gelirse uyarır. **GİB Portal'da: ilk yılın ilk numarasını belirler** | 1 |
| **Son e-Belge No**, **Son e-Belge Zamanı** (salt okunur) | Bu seride verilen son numara: entegratörün döndürdüğü (e-Fatura, e-Arşiv, e-İrsaliye, İrsaliye Yanıtı, Uygulama Yanıtı; ya da numarayı trebelge veriyorsa trebelge'nin verdiği) her numarada, öncekinden büyükse yazılır. Numarayı trebelge veriyorsa (GİB Portal, İş Net, Nilvera) sayaç buradan devam eder | İlk gönderimde dolar |
| **Şablon (XSLT)** | Alıcının gördüğü fatura görünümünü değiştirir; tutar ve veriler değişmez | GİB'in standart görünümü |
| **Varsayılan** | Seri seçilmemiş belgeler bu seriyle gider | İlk satır varsayılan olur |
| **Senaryo** | e-Fatura serisinde: müşterisinde ve müşteri grubunda senaryo olmayan faturalar için; e-İrsaliye serisinde: senaryosu boş irsaliyeler için | TICARIFATURA / TEMELIRSALIYE |

## Müşteri ve müşteri grubu

| Ayar | Nerede | Değiştirince ne olur | Boşsa |
| --- | --- | --- | --- |
| **e-Fatura Senaryosu** | Customer → e-Belge | Yeni faturaların senaryosu (GİB listesinden). **TICARIFATURA**'yı alıcı 8 gün içinde reddedebilir; **TEMELFATURA**'yı reddedemez | Müşteri grubu, sonra seri, sonra TICARIFATURA |
| **e-Fatura Senaryosu** | Customer Group → hesaplar tablosu, şirketin satırı | Senaryosu boş olan müşterilerin hepsini etkiler | Serinin senaryosu |
| **eFatura kullanıcısı** | Customer / Supplier | İşaretliyse belge e-Fatura, değilse e-Arşiv olur. GİB listesi yazar | e-Arşiv |
| **eIrsaliye kullanıcısı** | Customer / Supplier | İşaretliyse irsaliye müşteriye, değilse GİB'in sanal alıcısına gider ve PDF'i müşteriye e-postalanır | Sanal alıcı |
| **Posta kutusu: Varsayılan** | Customer / Supplier → e-Belge Posta Kutuları | Belgelerin gittiği posta kutusu | Birden çok kutu varsa **gönderim, biri seçilene kadar durur** |
| **Posta kutusu: Adres** | Aynı tablo | Fatura adresi bu olan belgeler bu kutuya gider | Varsayılan kutu |
| **Company Bank Account** | Customer | Faturaya yazılan IBAN bu hesaptan gelir; banka listesinde kendi para biriminde ilk sıradadır, varsayılan hesaptan önce | Ödeme şeklinin hesabı, sonra şirketin para birimindeki varsayılan hesap |
| **Tax ID** | Customer / Supplier | Belgenin alıcısını ve gelen belgenin göndericisini bulur; değişince GİB listesi yeniden aranır | Belge gönderilemez, gelen belge eşleşmez |

## Faturadaki e-Belge alanları

Belge gönderilene kadar değiştirilebilir, sonra kilitlenir; gönderim hata alırsa yeniden açılır.

| Alan | Etkisi | Boşsa |
| --- | --- | --- |
| **e-Belge Serisi** | Numaranın öneki ve görünüm | Türün varsayılan serisi |
| **e-Fatura Posta Kutusu** | Faturanın teslim edildiği kutu | Adresin, sonra carinin varsayılan kutusu |
| **e-Fatura Senaryosu** | Faturanın GİB senaryosu; alıcının reddetme hakkı, ihracat, yolcu beraberi, iade. İadeye izin vermeyen senaryo iadede TEMELFATURA olur | 301'li kalem varsa IHRACAT, 501'li kalem varsa YOLCUBERABERFATURA → müşteri → grup → seri → TICARIFATURA |
| **e-Belge Fatura Tipi** | Faturadaki bilgilerden çıkmayan tip: SARJ, SARJANLIK (senaryo ENERJI), TEKNOLOJIDESTEK (e-Arşiv). Listede GİB Kod Listeleri → Fatura Tipi'nde **Faturada Seçilir** olanlar çıkar | Tip kalemlerden ve vergilerden belirlenir |
| **Elektrikli Araç Şarjı**: araç plakası, şarj başlangıcı / bitişi, ESU rapor ID / tarihi, şarj ünitesi seri no | SARJ / SARJANLIK faturasında GİB'in istediği bilgiler | Şarj faturası durur |
| Satırda **Özel Matrah** | Özel matrahlı (801-812) kalemde KDV'nin hesaplandığı matrah | Özel matrahlı fatura durur |
| Satırda **Teknoloji Destek Cihazı**, **Cihaz IMEI / Seri No** | Teknoloji Destek faturasında kalemin cihazı | Teknoloji Destek faturası durur |
| **Yatırım Teşvik Belge No / Tarihi** (müşteriden gelir) | Doluysa fatura yatırım teşvik kapsamında: YATIRIMTESVIK senaryosu ya da e-Arşiv'de YTB tipleri | Normal fatura |
| Satırda **YTB Harcama Tipi**, **YTB Makine Adı / ID / Teçhizat Sıra No** | Yatırım teşvik faturasında kalemin harcama tipi ve makinesi | Harcama tipi kalemden gelir; yoksa yatırım teşvik faturası durur |
| **Ödeme Banka Hesabı** | e-Belgeye ödeme bilgisi olarak yazılan şirket IBAN'ı (KAMU'da zorunlu) | Müşterinin Company Bank Account'u → ödeme şeklinin hesabı → şirketin para birimindeki varsayılan banka hesabı |
| **Kamu ve SGK Bilgileri**: hizmetten faydalanan birim VKN / adı; SGK ilave fatura tipi, mükellef kodu / adı, dosya no, dönem | KAMU'da alıcı birim; SGK'ya giden faturada SGK'nın istediği alanlar | KAMU: müşteri; SGK: fatura durur |
| **Yolcu Beraberi (Tax Free)**: yolcunun adı, soyadı, uyruğu, pasaport no ve tarihi | YOLCUBERABERFATURA'da yolcu alıcı olarak bunlarla yazılır | Yolcu beraberi fatura durur |
| **IDIS Sevkiyat No** (fatura ve irsaliye), satırda **IDIS Etiket No** | IDIS ve IDISIRSALIYE'de satıcının SEVKIYATNO'su ve satırların ETIKETNO'ları; irsaliyeden faturaya geçer | IDIS belgesi durur |
| Satırda **HKS Künye No** (fatura ve irsaliye) | HKS faturasında ve HKSIRSALIYE'de malın 19 karakterli künyesi (KUNYENO); irsaliyeden faturaya geçer | HKS belgesi durur |
| **e-İrsaliye Senaryosu**, **e-İrsaliye Tipi** (irsaliyede) | İrsaliyenin GİB senaryosu; MATBUDAN tipi matbu irsaliyenin numarası ve tarihiyle gider | Seri → TEMELIRSALIYE; SEVK |
| **GİB Taşıma Şekli**, **Incoterm** | İhracat faturasında zorunlu; diğerlerinde yazılmaz | İhracat faturası durur |
| **DİİB Satırları** (DİİB → Satırlar) | Yalnız 702 kodlu satırda e-Belgeye yazılır; satış satırında seçilen DİİB Satırı'nın kodu gelir ve orada değiştirilemez | 702'li fatura onaylanamaz |

## Vergi şablonları (Item Tax Template)

**Dikkat:** şablondaki kod, o şablonu kullanan bütün yeni faturaların tipini değiştirir.

| Ayar | Değiştirince ne olur | Boşsa |
| --- | --- | --- |
| **Muafiyet kodu**: GİB Kod Listeleri → Muafiyet Kodu → ERPNext Kayıtları'nda Vergi Kategorisi'ne bağlanır, şablona değil | Fatura tipi kodun GİB'deki tipi olur (ISTISNA ya da IHRACKAYITLI); kod faturada görünür. 301 senaryo boşsa IHRACAT önerir | %0 KDV'li fatura gönderilemez |
| **Tevkifat kodu**: GİB Kod Listeleri → Tevkifat → ERPNext Kayıtları'nda şablona bağlanır | Fatura tipi TEVKIFAT olur; tevkif edilen KDV ödenecek tutardan düşer. Şablonda eksi oranlı satır da gerekir | Tevkifat yazılmaz |
| **Vazgeçilen KDV Oranı** | Yatırım teşvik istisnasında (308, 339) e-Belgeye bu oranla vazgeçilen KDV yazılır, fatura tutarına eklenmez; şablonun KDV oranı %0 kalır | 308 / 339 kodlu yatırım teşvik faturası gönderilemez |
| **Özel Matrah KDV Oranı** | Özel matrah kodlu (801-812) şablonda e-Belgeye kalemin Özel Matrah'ı üzerinden bu oranla KDV yazılır, ödenecek tutara eklenmez; şablonun KDV oranı %0 kalır | Özel matrahlı fatura gönderilemez |
| Vergiler tablosunda **GİB Vergi Kodu** | Satışta: hesabın vergi satırı e-Belgeye bu kodla yazılır (ÖTV, Konaklama Vergisi; KONAKLAMAVERGISI tipi). Alışta: gelen e-faturanın satırına şablon önerisi | Satışta KDV (0015) sayılır; alışta şablon önerilmez |

## Vergi kategorisi (Tax Category)

| Ayar | Değiştirince ne olur | Boşsa |
| --- | --- | --- |
| **e-Belge Yönü** (Satış / Alış) | Kategorinin hangi taraf için olduğu; iade kategorisi belgesinin tarafındadır (satış iadesi Satış, alış iadesi Alış). Yalnız Alış kategorilerinde bağlı şablon (Kalem → Vergi) alış şablonudur: gelen e-faturada hesabı ve önerisi ondan gelir. Satış belgesinde Alış kategorisi ya da alış şablonu kaydederken uyarılır | Kategori yön bildirmez; şablonları alış şablonu sayılmaz, uyarı olmaz |

## Ödeme, birim, şirket ve kalem

| Ayar | Nerede | Etkisi | Boşsa |
| --- | --- | --- | --- |
| **ERPNext Kayıtları** (Mode of Payment) | GİB Kod Listeleri → Ödeme Şekli | Faturaya ödeme şekli kodu yazılır. GİB görünümü IBAN'ı yalnız 42'de gösterir | Ödeme bilgisi yazılmaz |
| **Type = Bank** | Mode of Payment | IBAN yalnız bu türde yazılır | IBAN yazılmaz |
| **Is Default**, **IBAN** | Bank Account | e-Belgenin varsayılan ödeme IBAN'ı (muhasebe hesabının para birimi şirketinkinden farklıysa kullanılmaz): başka hesap bulunamayan faturalara (KAMU'nun zorunlu IBAN'ı dahil) yazılır | IBAN yazılmaz |
| **e-Belge Banka Listesinde** | Bank Account | Hesap faturanın banka listesine yazılır (şirketin para birimindeyse her faturada, değilse faturanın ya da fiyat listesinin para birimi buysa) | Liste yok; tek hesap yazılır |
| **SWIFT Number** | Bank | Yurt dışındaki müşterinin faturasında hesabın açıklamasına yazılır | SWIFT yazılmaz |
| **ERPNext Kayıtları** | GİB Kod Listeleri → Birim Kodu | Bağlanan birimlerin (UOM) GİB kodu. Yanlış kod alıcıda yanlış birim gösterir. UOM'daki Common Code'u sonradan değiştirmek e-Belgeyi etkilemez | O birimi kullanan belge gönderilemez |
| **MERSİS No**, **Ticaret Sicil No**, **Website** | Company | Gönderilen bütün e-belgelerde görünür | Yazılmaz |
| **Fax** | Company | Şirketin iletişim bilgisinde faks olarak yazılır | Yazılmaz |
| **MERSİS No** | Customer | Müşterinin taraf bilgisinde yazılır | Yazılmaz |
| **Customer Naming By** | Selling Settings | "Customer Name" dışındaki seçimde müşterinin kodu, faturada müşteri no (`MUSTERINO`) olarak yazılır | Ad ile adlandırmada müşteri no yazılmaz |
| **State** | Address | Adresin bölgesi (`Region`) | Yazılmaz |
| **Varsayılan gider hesabı** | Company | Gelen faturada kalemi eşleşmeyen satırlar buraya yazılır | Eşleşmeyen satırı olan faturadan **taslak oluşturulamaz** |
| **Customs Tariff Number (GTİP)** | Item | İhracat faturasında 12 hane zorunlu | İhracat faturası durur |
| **Supplier Items** | Item | Gelen faturada kalemi tedarikçinin koduyla ya da adıyla bulur. **Yanlış eşleşme sonraki faturalarda tekrarlanır**; düzeltmek için satırı buradan düzeltin | Kalemi siz seçersiniz |
| **TCKN / Pasaport No** | Driver | e-İrsaliyede şoförün kimliği | Şoförlü irsaliye gönderilemez |
| **GİB Kod Listeleri** | e-Belge menüsü | Seçim listelerini belirler; adları değiştirebilir, kod ekleyebilirsiniz | Silinen hazır kod güncellemede geri gelir |
