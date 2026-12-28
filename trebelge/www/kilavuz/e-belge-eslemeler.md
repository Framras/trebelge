# e-Belge Alan Eşlemeleri

e-Belgedeki (UBL-TR) her alanın ERPNext'te nereden geldiği ve nereye yazıldığı. Diğer sayfalar: [Kullanım](/kilavuz/e-belge) · [Ayarlar ve etkileri](/kilavuz/e-belge-ayarlar)

Parantez içindeki adlar ERPNext alan adlarıdır; formda bu adla arayabilirsiniz.

## Gelen e-Fatura → Alış Faturası

| e-Fatura | Alış Faturası |
| --- | --- |
| Gönderenin VKN/TCKN'si | Tedarikçi: Tax ID (`tax_id`) aynı olan |
| Fatura no (`ID`) | Supplier Invoice No (`bill_no`) |
| Fatura tarihi (`IssueDate`) | Supplier Invoice Date (`bill_date`); kayıt tarihi bugündür |
| Para birimi, kur | `currency`, `conversion_rate` |
| Son ödeme tarihi (`PaymentDueDate`) | `due_date`; yoksa tedarikçinin ödeme koşulu |
| Ödenecek tutar (`PayableAmount`) | Genel toplamla karşılaştırılır; farklıysa yorum eklenir |

### Satırlar

| e-Fatura satırı | Alış Faturası satırı |
| --- | --- |
| Alıcı kalem kodu (`BuyersItemIdentification`: tedarikçinin yazdığı bizim kodumuz) | 1. eşleşme: Item Code (etkin kalem) |
| Barkod (`AdditionalItemIdentification`, GİB türü olmayan: KUNYENO, ILAC, TIBBICIHAZ, TELEFON, TABLET_PC, DIGER, ETIKETNO dışında) | 2. eşleşme: Item → Barcodes; yalnız tek bir etkin kalemde varsa |
| Satıcı kalem kodu (`SellersItemIdentification`) | 3. eşleşme: Item → Supplier Items → `supplier_part_no` |
| Kalem adı (`Item/Name`) | 4. eşleşme: Item → Supplier Items → Supplier Part Name (daha önce eşleştirdiğiniz ad) |
| Kod ve ad birlikte | e-Belge Kalemi (`ebelge_item`), salt okunur |
| Parti (`ItemInstance/LotIdentification`: `LotNumberID`, `ExpiryDate`) | e-Belge Lotları (`ebelge_lots`), salt okunur: "LOT-A (SKT 31-01-2027), LOT-B"; parti (Batch) kaydı oluşturulmaz |
| Ek kalem kimlikleri (`AdditionalItemIdentification/ID` ve `schemeID`) | e-Belge Ek Kimlikleri (`ebelge_item_ids`), salt okunur, türüyle: "KUNYENO 1231231231231231123" (HKS künyesi), "TELEFON 356938035643809" |
| Miktar, birim | `qty`, `uom` (GİB Kod Listeleri → Birim Kodu → ERPNext Kayıtları ile; koda birden çok birim bağlıysa Varsayılan olan); ayrıca e-Belge Miktarı, e-Belge Birimi |
| Satır tutarı ÷ miktar | `rate`; ayrıca e-Belge Birim Fiyatı |

### Vergiler

| e-Faturadaki vergi | Vergi satırı |
| --- | --- |
| Her KDV oranı, her tevkifat kodu, diğer vergiler | Her biri için bir satır; tevkifat eksi tutarla |
| Oran, matrah, vergi | e-Belge Vergisi (`ebelge_tax`), salt okunur |
| Vergi kategorisi | Tedarikçinin vergi kategorisi, yoksa şirket ayarlarındaki Alış Vergi Kategorisi; ERPNext kalemlerin şablonunu buna göre seçer |
| Hesap | 1. satıra seçilen şablon, ya da tek alış şablonu (yalnız e-Belge Yönü Alış kategorilerde bağlı), 2. aynı verginin son kaydedildiği hesap, 3. KDV'de o oranın en çok kullanılan hesabı, 4. siz seçersiniz. 2 ve 3'te KDV için satış KDV'si hesabı (Root Type'ı Liability olan) verilmez |

**DİİB (702):** satırdaki alıcı DİİB satır kodu (`Delivery/Shipment/TransportHandlingUnit/CustomsDeclaration/IssuerParty/PartyIdentification/ID`, schemeID ALICIDIBSATIRKOD) → satırın DİİB Satır Kodu (`gib_diib_line_code`); şirketin tek onaylı DİİB'i satırın DİİB'i (`diib`) olur ve aynı kodlu DİİB satırı `diib_line` olarak seçilir; değilse kullanıcı seçer.

**Önceki belgeler:** e-Faturanın adını verdiği irsaliyeler (`DespatchDocumentReference`: bizim Alış İrsaliyemizin Supplier Delivery Note'u) ve siparişler (`OrderReference`, satırda `OrderLineReference`: bizim Satın Alma Siparişimiz ve satır no'su) satırları o belgelerin satırlarına bağlar; taslak alış faturası ERPNext'in kendi bağlantı alanlarıyla (`purchase_receipt`/`pr_detail`, `purchase_order`/`po_detail`) o satırlara karşı yapılır, tutarlar e-Faturadaki gibi kalır.

**IBAN (`PaymentMeans/PayeeFinancialAccount`):** kayıtta gösterilir: tedarikçinin banka hesabında varsa hangisi olduğu, yoksa uyarı ve **IBAN'ı Tedarikçiye Ekle** düğmesi. Düğme tedarikçiye ait, IBAN'ı dolu yeni bir Bank Account formu açar; bankayı seçip siz kaydedersiniz, kendiliğinden kayıt oluşturulmaz.

**Aktarılmaz:** notlar, ödeme şekli, fatura altı indirim.

## Gelen e-İrsaliye → Alış İrsaliyesi

| e-İrsaliye | Alış İrsaliyesi |
| --- | --- |
| Gönderenin VKN/TCKN'si | Tedarikçi: `tax_id` |
| İrsaliye no | Supplier Delivery Note (`supplier_delivery_note`) |
| Alıcı kalem kodu, barkod, satıcı kalem kodu, kalem adı | Kalem: e-Faturadaki sırayla eşleşir (yukarıda) |
| Kalem adı, miktar, birim | e-Belge Kalemi, e-Belge Miktarı, e-Belge Birimi |
| Parti (`ItemInstance/LotIdentification`: `LotNumberID`, `ExpiryDate`) | e-Belge Lotları (`ebelge_lots`), salt okunur: "LOT-A (SKT 31-01-2027), LOT-B"; parti (Batch) kaydı oluşturulmaz |
| Ek kalem kimlikleri (`AdditionalItemIdentification/ID` ve `schemeID`) | e-Belge Ek Kimlikleri (`ebelge_item_ids`), salt okunur, türüyle: "KUNYENO 1231231231231231123" (HKS künyesi), "TELEFON 356938035643809" |
| Sizin girdiğiniz teslim alınan / reddedilen | `qty`, `rejected_qty` |

**Ülke:** gelen belgedeki adreste ülke kodu (`IdentificationCode`) yoksa ülke adından bulunur: o adda ERPNext Country ve onun bağlı olduğu GİB ülke kodu, yoksa GİB ülke listesindeki ad. Bulunamazsa adres ülkesiz kalır; bu belgeye yanıt verilirken ülke eksik diye uyarılır.

## Gelen iade faturası → Satış İadesi

| e-Fatura | Satış İadesi |
| --- | --- |
| İade edilen faturanın numarası (`BillingReference`) | Asıl satış faturası (`return_against`) |
| Alıcı kalem kodu | 1. eşleşme: Item Code |
| Satıcı kalem kodu | 2. eşleşme: Item → Customer Items → `ref_code`; 3. eşleşme: Item Code |
| Kalem adı | 4. eşleşme: Item Name |
| Miktar | `qty` (eksi) |

## Gönderen → yeni Tedarikçi

| e-Belge | Supplier |
| --- | --- |
| VKN/TCKN | `tax_id`; 11 hane ise Individual |
| Unvan ya da ad soyad | `supplier_name` |
| Vergi dairesi adı ya da kodu | Vergi Dairesi (`vergi_dairesi`) |
| Adres, ilçe, il, posta kodu, ülke | `address_line1`, `address_line2`, `city`, `pincode`, `country` |
| Telefon, e-posta | `mobile_no`, `email_id` |

## Satış Faturası → e-Fatura / e-Arşiv

| Satış Faturası | e-Fatura |
| --- | --- |
| e-Belge Serisi + entegratörün sayacı | Fatura no (`ID`) |
| e-Fatura Senaryosu (GİB Kod Listeleri → Senaryo (ProfileID)), eFatura kullanıcısı, iade, 301 kodu | Senaryo (`ProfileID`) |
| e-İrsaliye Senaryosu, e-İrsaliye Tipi, Matbu İrsaliye No / Tarihi (irsaliye) | `ProfileID`, `DespatchAdviceTypeCode`, `AdditionalDocumentReference` (`DocumentType` MATBU) |
| Kalem vergi şablonlarındaki GİB kodları, iade | Fatura tipi (`InvoiceTypeCode`) |
| `posting_date`, `posting_time` | Tarih ve saat |
| `currency`, `conversion_rate`; şirketin para birimi (Company → Default Currency) | Para birimi; fatura şirketin para biriminden farklıysa kur (`PricingExchangeRate`: kaynak fatura, hedef şirketin para birimi) |
| Yazıyla tutar, Remarks ve diğer uygulamaların notları | `Note` |
| `po_no` ve `po_date` (ikisi de dolu olmalı); yalnız bütün satırlar tek müşteri siparişindense ya da hiç satış siparişi yoksa | Sipariş (`OrderReference/ID`, `IssueDate`) |
| Satırlar tek satış siparişinden geliyorsa onun adı | `OrderReference/SalesOrderID` |
| Delivery Note → İrsaliye No ve tarihi | İrsaliye (`DespatchDocumentReference`) |
| `from_date`, `to_date` (ikisi de doluysa; SGK dönemi ve şarj süresi önceliklidir) | Fatura dönemi (`InvoicePeriod`) |
| İadede asıl faturanın e-belge no ve tarihi | `BillingReference` |
| Mode of Payment'ın bağlı olduğu kod (GİB Kod Listeleri → Ödeme Şekli → ERPNext Kayıtları) | `PaymentMeansCode` |
| Bank Account → IBAN | `PayeeFinancialAccount` |
| Bank Account → Bank, Branch Code | `PayeeFinancialAccount/FinancialInstitutionBranch` (şube adı, banka adı) |
| Bank → SWIFT Number (yurt dışındaki müşteri) | `PayeeFinancialAccount/PaymentNote` ("SWIFT: …") |
| Payment Schedule satırı → Due Date | O satırın ödeme şeklinde `PaymentMeans/PaymentDueDate` (her vade satırı ayrı yazılır) |
| Payment Schedule satırı → Description | `PaymentMeans/InstructionNote` |
| `due_date` | Son ödeme tarihi (`PaymentTerms/PaymentDueDate`) |
| `payment_terms_template` | `PaymentTerms/Note` |
| `shipping_address_name`, fatura adresinden farklıysa | `DeliveryAddress` |
| `net_total` | Matrah (`TaxExclusiveAmount`) |
| `grand_total`; tevkifat ve ihraç kayıtlıda matrah + tam KDV | `TaxInclusiveAmount` |
| `rounded_total`, yoksa `grand_total` | Ödenecek (`PayableAmount`) |

### Satırlar

| Satış Faturası satırı | e-Fatura satırı |
| --- | --- |
| `idx` | Satır no |
| `item_name`, `description` | Ad, açıklama |
| `item_code` | Satıcı kalem kodu |
| `customer_item_code` (Item → Customer Items) | Alıcı kalem kodu |
| `brand`, yoksa Item → Brand | Marka (`BrandName`) |
| Item → Default Manufacturer Part No | Üretici kalem kodu (`ManufacturersItemIdentification`) |
| `barcode`, yoksa Item → Barcodes (satırın birimindeki ya da birimsiz olanlar) | Ek kalem kimliği (`AdditionalItemIdentification`), türsüz |
| Item → Country of Origin (GİB ülke listesine bağlı) | Menşe ülke (`OriginCountry`) |
| Item → Customs Tariff Number (yalnız rakamları) | GTİP (`CommodityClassification`); ihracat ve DİİB satırlarında GTİP teslimat bilgisinde, yatırım teşvikte sınıflandırma harcama tipi olduğundan burada yazılmaz |
| `qty`, birimin bağlı olduğu GİB kodu (GİB Kod Listeleri → Birim Kodu → ERPNext Kayıtları) | Miktar, birim |
| `price_list_rate`, yoksa `net_amount` ÷ `qty` | Birim fiyat |
| Liste tutarı − `net_amount` | İndirim (`AllowanceCharge`) |
| `net_amount` | Satır tutarı |
| Müşteri sipariş satır no (şirket ayarındaki **Satır No Alanı**); boşsa ve şema istiyorsa siparişteki satır sırası | `OrderLineReference/LineID` |
| `dn_detail`: irsaliye satırının no'su, irsaliyenin İrsaliye No ve tarihi (yalnız faturanın adını verdiği e-İrsaliye) | `DespatchLineReference` (`LineID`, `DocumentReference`) |
| Siparişteki satır sırası | `OrderLineReference/SalesOrderLineID` |
| Satırın siparişinin müşteri sipariş no ve tarihi, satış siparişinin adı | `OrderLineReference/OrderReference` (`ID`, `SalesOrderID`, `IssueDate`) |
| Satırın teslim edildiği irsaliyenin tarihi (stok güncelleyen faturada faturanın tarihi) | `Delivery/ActualDeliveryDate` |
| Satış siparişi satırının teslim tarihi (termin) | `Delivery/LatestDeliveryDate` |

### Satıcı, alıcı ve adres

| e-Fatura | Satıcı | Alıcı |
| --- | --- | --- |
| VKN/TCKN | Company `tax_id` | Customer `tax_id` |
| Unvan | `company_name` | `customer_name` |
| Vergi dairesi | `vergi_dairesi` | `vergi_dairesi` |
| Telefon, e-posta | `phone_no`, `email` | `contact_mobile`, `contact_email` |
| Adres | `company_address` | `customer_address` |
| Faks | `fax` | — |
| MERSİS no | `mersis_no` | `mersis_no` |
| Ticaret sicil, web sitesi | `ticaret_sicil_no`, `website` | — |
| Müşteri no (`MUSTERINO`) | — | Müşterinin kodu (`name`), Selling Settings → Customer Naming By "Customer Name" değilse |

Adres kaydından: sokak = `address_line1` + `address_line2`, ilçe = `county`, il = `city`, posta kodu = `pincode`, bölge (`Region`) = `state`, ülke = `country`.

### İhracat ve DİİB

| ERPNext | e-Fatura |
| --- | --- |
| Müşteri adı, vergi no, adresi | `BuyerCustomerParty`; belgenin alıcısı Ticaret Bakanlığı'dır |
| `incoterm` | Teslim şekli |
| `gib_transport_mode` | Taşıma şekli |
| Item → `customs_tariff_number` | GTİP |
| `gib_diib_line_code` (702) | Alıcının DİİB satır kodu (alan trtaxoffices'in; teklif, sipariş, irsaliye, fatura ve alış belgelerinde aynı ad) |
| `diib` | Satırın Dahilde İşleme İzin Belgesi (TR DIIB, trtaxoffices): satışta müşterinin, alışta şirketin onaylanmış belgesi |

## Alış İadesi → e-Fatura / e-Arşiv

Satış faturasıyla aynıdır; farkları:

| Alış İadesi | e-Fatura |
| --- | --- |
| Supplier `tax_id`, `supplier_name`, `vergi_dairesi`, `supplier_primary_address` (yoksa varsayılan fatura adresi, o da yoksa belgedeki `supplier_address`) | Alıcı |
| Asıl alış faturasının `bill_no` ve `bill_date` alanları | `BillingReference` |
| Item → Supplier Items → `supplier_part_no` (tedarikçinin kodu) | Alıcı kalem kodu |
| Sipariş, irsaliye, ödeme ve teslimat alanları | Yazılmaz |

## İrsaliye → e-İrsaliye

| Delivery Note | e-İrsaliye |
| --- | --- |
| e-Belge Serisi + entegratörün sayacı | İrsaliye no |
| `posting_date`, `posting_time` | Düzenleme ve sevk tarihi, saati |
| `remarks` | `Note` |
| `po_no`, `po_date`; yalnız bütün satırlar tek müşteri siparişindense ya da hiç satış siparişi yoksa | Sipariş (`OrderReference/ID`, `IssueDate`) |
| Satırlar tek satış siparişinden geliyorsa onun adı | `OrderReference/SalesOrderID` |
| `shipping_address_name`, yoksa `customer_address` | Teslimat adresi |
| `dispatch_address_name` | Sevk adresi |
| `transporter` (Supplier) | Taşıyıcı |
| Driver → `full_name`, `nationality_id` | Şoför |
| `vehicle_no` | Plaka |
| **GİB Taşıma Şekli** (`gib_transport_mode`) | `ShipmentStage/TransportModeCode` |
| **Dorse Plakası** (`gib_trailer_plate`) | `TransportHandlingUnit/TransportEquipment/ID` (`DORSEPLAKA`; Türk plakası değilse `YABANCIDORSEPLAKA`) |
| `lr_no`, `lr_date` (taşıyıcının taşıma belgesi) | `Delivery/TrackingID`, `Delivery/ActualDeliveryDate` |
| `total_net_weight`, satırların ağırlık birimi (birimler aynıysa ve GİB birim koduna bağlıysa) | `Shipment/NetWeightMeasure` |
| Onaylı Packing Slip'lerin brüt ağırlıkları toplamı (aynı koşulla) | `Shipment/GrossWeightMeasure` |
| Her onaylı Packing Slip: koli no aralığı, koli sayısı | `TransportHandlingUnit/ActualPackage` (`ID`, `Quantity`) |
| `contact_person` → `contact_display`, `contact_mobile`, `contact_email` | `DeliveryCustomerParty/DeliveryContact` |
| Satır `description`, kalem adından farklıysa | Satır `Note` |
| `qty`, birimin bağlı olduğu GİB kodu (GİB Kod Listeleri → Birim Kodu → ERPNext Kayıtları) | Miktar, birim |
| Kalem kodları, marka, barkod, menşe, GTİP | Satış faturasındaki gibi (`Item`) |
| Müşteri sipariş satır no, yoksa siparişteki satır sırası, yoksa `idx` | `OrderLineReference/LineID` |
| Satırın siparişinin müşteri sipariş no ve tarihi, satış siparişinin adı | `OrderLineReference/OrderReference` |
| Satış siparişi satırının teslim tarihi (termin) | Satır `Shipment/Delivery/LatestDeliveryDate` |

**İrsaliye Yanıtı:** her satır, yanıtlanan e-İrsaliye satırının kalemini gönderenin yazdığı gibi (kodlar, marka, barkod, menşe, GTİP, partiler) tekrarlar.

**Sıcak satış (Stock Entry):** aynıdır; alıcı "Muhtelif Müşteriler", adresler `source_warehouse_address` ve `target_warehouse_address` alanlarından gelir.

**İrsaliye Yanıtı, sipariş:** gelen e-İrsaliyenin satırları Satın Alma Siparişi satırlarına bağlıysa (kayıttaki "Önceki Belge"), yanıtta sipariş yazılır: tüm satırlar tek siparişe bağlıysa yanıtta `OrderReference` (sipariş adı ve tarihi) ve satırlarda yalnız sipariş satır no'su (`OrderLineReference/LineID`); birden çok siparişte her satır kendi siparişiyle.
