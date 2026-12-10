# GİB UBL-TR doğrulama dosyaları

`trebelge.gib_validation` bu klasördeki dosyalarla çalışır.

| Klasör | Kaynak | Sürüm |
|---|---|---|
| `xsd/` | GİB [UBL-TR 1.2.1 Paketi](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/UBL-TR1.2.1_Paketi.zip) → `xsdrt/maindoc`, `xsdrt/common` | UBL 2.1 / UBL-TR 1.2.1 |
| `schematron/` | GİB [e-FaturaPaketi (29)](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/e-FaturaPaketi%20(29).zip) → `schematron/` (`.txt` dosyaları UTF-8'e çevrildi) | 24.08.2026 paketi (`History.txt` son kayıt 20260701; 24.08 düzeltmesi History'ye yazılmamış) |
| `samples/` | UBL-TR 1.2.1 Paketi → `xml/` içinden iki örnek fatura (testler için) | 12.01.2026 paketi |
| `samples/signed/` | GİB [e-Fatura Paketi](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/e-FaturaPaketi.zip) → `xml/1_TEMEL_FATURA.xml`: GİB'in mali mühürle imzalı örneği (test sertifikası "e-Fatura Deneme A.Ş."); imza kanonikleştirmesinin testi için | 27.07.2026 paketi |
| `xsd/envelope/` | GİB [e-FaturaPaketi (29)](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/e-FaturaPaketi%20(29).zip) → `xsd/Envelope/` (zarf şeması, UBL 2.1: `PackageProxy_1_2.xsd`). `Package_1_2.xsd` değiştirildi: UBL şemaları `../maindoc/` yolundan okunur; kullanıcı açma/kapama (HR-XML) içe aktarımı çıkarıldı. `trebelge.zarf` kullanır. | 24.08.2026 paketi |
| `samples/zarf/` | Aynı paketin `xml/` klasöründen: fatura zarfı ile Merkez ve posta kutusu sistem yanıtları (zarf testleri için) | 24.08.2026 paketi |
| `earsiv/` | GİB [e-Arşiv Paketi v1.20](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/earsiv_paket_v1.20.zip): `eArsiv.xsd` (e-Arşiv raporu) ile içe aktardığı XAdES / XMLDSig şemaları ve `earsiv_schematron.xsl` (derlenmiş şematron; hata başına bir satır metin yazar, `document-uri` kullandığı için Saxon ile çalışır). `trebelge.earsiv_report` kullanır. | v1.20 paketi |
| `xslt/` | GİB'in standart görsel şablonları: `fatura.xslt` = UBL-TR 1.2.1 Paketi `general.xslt`; `irsaliye.xslt` = paketteki `IDIS_Irsaliye.xml` örneğine gömülü e-İrsaliye şablonu. Şirket kendi şablonunu yüklemediğinde kullanılır (`gib_default_xslt`). | 12.01.2026 paketi |
| `iso-schematron/` | [ISO Schematron XSLT2 iskeleti](https://github.com/Schematron/schematron), MIT lisansı | master, 2026-11-28 |
| `compiled/` | `schematron/` dosyalarının XSLT 2'ye derlenmiş hali | `compile_schematron()` çıktısı |
| `kod_listeleri/` | GİB [UBL-TR 1.2.1 Kılavuzları](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/UBLTR_1.2.1_Kilavuzlar.zip) → `KOD LİSTELERİ/UBL-TR Kod Listeleri - V 1.43.pdf`; `tax_exemption_reasons.json` bu PDF'in 1.8 bölümünden (istisna / muafiyet kodları, resmi adlarıyla). 501 şematronda var, Kod Listeleri'nde adı yok: adı ve "KDV hesaplanır" kuralı GİB [e-Fatura Uygulaması Gümrük İşlemleri Kılavuzu](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/Gumruk_Islemleri_Kilavuzu_Versiyon_1.8.zip) (v1.8) ve örnek `samples/ubltr/YOLCUBERABER.xml`'den (`tax_exemption_reasons.json`'da `source` alanı, `scenarios.json` → `exemption_tax_charged`). | V1.43, Temmuz 2026 |

## GİB yeni paket yayımladığında

GİB düzeltilmiş paketi bazen eski dosyanın üzerine yazmaz, yeni adla yayımlar (ör. `e-FaturaPaketi (29).zip`).
Güncel paketi https://ebelge.gib.gov.tr/duyurular.html sayfasındaki en yeni "e-Fatura Paketi" duyurusunun
kendi bağlantısından indirin.

1. `schematron/` (ve gerekiyorsa `xsd/`) dosyalarını yenileriyle değiştirin.
2. Derlenmiş şematronu yeniden üretin:
   `bench --site <site> execute trebelge.gib_validation.compile_schematron`
3. `bench --site <site> run-tests --module trebelge.tests.test_gib_validation`
4. Tabloyu güncelleyin.

## Notlar

- GİB şematronu XPath 2.0 kullanır; lxml (XSLT 1.0) çalıştıramaz. Şematron SaxonC-HE
  (`saxonche`, açık kaynak sürüm, lisans anahtarı gerekmez) ile çalışır; XSD doğrulaması lxml ile.
- e-Arşiv faturaları GİB'in `type='earchive'` parametresiyle doğrulanır
  (`validate_schematron(xml, earchive=True)`, bkz. `schematron/Aciklamalar.txt`).
- `samples/TemelFaturaOrnegi.xml` güncel şematronun fatura numarası ve TCKN kurallarına
  takılır; testler bunu bilinen hata olarak kullanır.
