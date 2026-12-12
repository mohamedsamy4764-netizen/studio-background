# Studio Background

**غيّر خلفية صور الاستوديو دفعة واحدة** — بيقص الشخص، ويحط وراه خلفية جديدة (Radial، Linear، قماش مرسوم، لون، أو صورة)، ويطلّع الصور بكذا مقاس، ويشتغل مع Lightroom وPhotoshop.

**Replace the backdrop of studio portraits in batches** — cuts the person out, puts a new background behind them (radial, linear, painted canvas, solid or an image), exports several sizes, and works with Lightroom and Photoshop.

---

### 👉 صفحة التسطيب · Install page: **https://mohamedsamy4764-netizen.github.io/studio-background/**

## التسطيب بسطر واحد · One-line install

**Mac** — افتح Terminal والصق · open Terminal and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/mohamedsamy4764-netizen/studio-background/main/install.sh | bash
```

**Windows** — افتح PowerShell والصق · open PowerShell and paste:

```powershell
irm https://raw.githubusercontent.com/mohamedsamy4764-netizen/studio-background/main/install.ps1 | iex
```

نفس السطر بيحدّث البرنامج بعد كده، وإعداداتك بتفضل زي ما هي.
Run the same line again to update; your settings are kept.

محتاج نت أول مرة بس (حوالي ١.٥ جيجا: البرنامج وموديل القص). بعد كده بيشتغل على جهازك، وصورك ما بتترفعش على أي حتة.
Needs internet the first time only (about 1.5 GB: the app and the cutout model). After that it runs on your computer and your photos are never uploaded.

## الربط بـ Lightroom (أول مرة بس) · Link to Lightroom (first time only)

1. افتح البرنامج ودوس **«ربط بـ Lightroom»** في الشريط اللي فوق، لحد ما يبقى «مربوط بـ Lightroom ✓».
   Open the app and press **Link to Lightroom** in the top bar.
2. اقفل Lightroom وافتحه تاني. · Quit and reopen Lightroom.
3. في شاشة Export: **Post-Processing ← After Export ← Studio Background** (مش «Open in Other Application»).
   In the Export window: **Post-Processing → After Export → Studio Background** (not “Open in Other Application”).
4. اعمل Export عادي: البرنامج بيفتح والصور جوّاه. اظبط على صورة، دوس «جهّز كل الصور»، وبعدين Export.
   Export as usual: the app opens with the photos. Set up one photo, press “Prepare all photos”, then Export.

## إيه اللي فيه · What it does

- **قص دقيق:** بيستخدم Photoshop اللي على جهازك لو موجود (Select Subject)، ولو مش موجود بيستخدم موديل القص اللي جوّاه. وبعدين بينضّف الحواف بالاستفادة من إن خلفية الاستوديو لونها معروف.
  **Accurate cutouts:** uses your own Photoshop when installed (Select Subject), otherwise the built-in model, then cleans the edges using the known studio backdrop.
- **خلفيات:** Radial، Linear، قماش مرسوم، ٣ ألوان، نور بيتبع الشخص، أرضية، ونور خفيف على الأطراف عشان الشخص يبان طبيعي.
  **Backgrounds:** radial, linear, painted canvas, three-colour, light that follows the person, floor, and a subtle edge light so the person blends in.
- **مكان الشخص:** سنتر تلقائي على الوش من غير ما يقص إيد، وتحريك وتكبير بالماوس.
  **Placement:** automatic centring on the face without cutting a hand, plus drag and zoom.
- **Export:** كذا مقاس مرة واحدة (تسليم، بوست 4:5، ستوري 9:16، طباعة)، لوجو، وPNG شفاف.
  **Export:** several sizes at once, logo, transparent PNG.
- **Lightroom Classic:** بعد الـ export تلقائياً، أو Edit In من غير export خالص.
  **Lightroom Classic:** automatically after export, or Edit In with no export at all.
- **عربي وEnglish**، Undo بـ ⌘Z / Ctrl+Z، وZoom بحرف Z.

## الخصوصية · Privacy

البرنامج بيشتغل بالكامل على جهازك. لو بتستخدم Photoshop وإعداد Select Subject عندك على **Cloud**، Photoshop نفسه بيبعت الصورة لـ Adobe عشان يقصها؛ تقدر تخليه **Device** من Settings ← Image Processing.
Everything runs on your computer. If you use Photoshop with Select Subject set to **Cloud**, Photoshop itself sends the photo to Adobe; set it to **Device** under Settings → Image Processing to keep it local.

## مصادر مفتوحة مستخدمة · Open-source parts

[rembg](https://github.com/danielgatis/rembg) · [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) · [OpenCV](https://opencv.org) (YuNet face detector) · NumPy · Pillow · SciPy · tifffile
