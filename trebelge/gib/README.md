# GİB UBL-TR doğrulama dosyaları

`trebelge.gib_validation` bu klasördeki dosyalarla çalışır.

| Klasör | Kaynak | Sürüm |
|---|---|---|
| `xsd/` | GİB [UBL-TR 1.2.1 Paketi](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/UBL-TR1.2.1_Paketi.zip) → `xsdrt/maindoc`, `xsdrt/common` | UBL 2.1 / UBL-TR 1.2.1 |
| `schematron/` | GİB [e-Fatura Paketi](https://ebelge.gib.gov.tr/dosyalar/kilavuzlar/e-FaturaPaketi.zip) → `schematron/` (`.txt` dosyaları UTF-8'e çevrildi) | `History.txt` son kayıt 20260701 |
| `samples/` | UBL-TR 1.2.1 Paketi → `xml/` içinden iki örnek fatura ve GİB'in örnek görsel şablonu `general.xslt` (testler için) | 12.01.2026 paketi |
| `iso-schematron/` | [ISO Schematron XSLT2 iskeleti](https://github.com/Schematron/schematron), MIT lisansı | master, 2026-11-28 |
| `compiled/` | `schematron/` dosyalarının XSLT 2'ye derlenmiş hali | `compile_schematron()` çıktısı |

## GİB yeni paket yayımladığında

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
