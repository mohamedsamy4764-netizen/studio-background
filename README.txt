Studio Background
=================
برنامج بيغيّر خلفية صور الاستوديو دفعة واحدة: بيقص الشخص ويحط وراه خلفية جديدة
(gradient أو لون أو صورة)، ويطلّع الصور بكذا مقاس، وممكن يتربط بـ Lightroom.
بيشتغل على جهازك من غير نت بعد أول مرة، والصور ما بتترفعش على أي حتة.

محتاج: ماك (Apple Silicon أو Intel)، ونت أول مرة بس، وحوالي ٢ جيجا مساحة فاضية.


على Windows
----------
دبل كليك على Setup.bat بدل Setup.command. هيسطّب كل حاجة ويعمل اختصار
«Studio Background» على الـ Desktop وفي قايمة Start.
لـ Lightroom على Windows: الـ Edit In بيتختار منه الملف
%LOCALAPPDATA%\Studio Background\venv\Scripts\studio-background-edit-in.exe
والتسطيب بسطر واحد مشروح في README.md.


التسطيب (مرة واحدة بس)
----------------------
١. فُك الضغط، وانقل فولدر «Studio Background» للمكان اللي هيفضل فيه
   (مثلاً Documents أو Applications). يُفضّل ما تنقلوش بعد التسطيب.

٢. دبل كليك على «Setup.command».

   الماك هيقولك إنه مش قادر يتأكد من الملف، لإنه مش من App Store. ده طبيعي:
   - دوس Done (أو Cancel).
   - افتح System Settings ← Privacy & Security.
   - انزل لتحت هتلاقي سطر عن «Setup.command»، دوس Open Anyway،
     وادخل باسورد الماك.
   - دبل كليك على الملف تاني ودوس Open.

   هيفتح شباك Terminal ويجهّز البرنامج لوحده (كام دقيقة)، وبعدين يفتح
   البرنامج في المتصفح.

   لو حابب تتخطى رسالة الماك: افتح Terminal والصق السطر ده، واسحب فولدر
   البرنامج جوّه الشباك بعد المسافة قبل ما تدوس Enter:
       xattr -dr com.apple.quarantine


بعد كده
-------
- افتح «Studio Background.app» (هيظهر في الفولدر بعد التسطيب). البرنامج هيفتح
  في المتصفح من غير شباك Terminal. تقدر تحطه في الـ Dock.
- عشان تقفله: زرار «اقفل» فوق في البرنامج.
- أول مرة تقص فيها صور، هينزّل موديل القص (حوالي ١ جيجا). استنى لحد ما يخلص.


القص بـ Photoshop (تلقائي)
-------------------------
لو Photoshop متسطب على الجهاز، البرنامج بيقص بيه في الخلفية (Select Subject)،
لإنه الأدق، وبعدين بيكمّل هو الخلفيات والمقاسات والـ export.
- أول مرة الماك هيسأل إذا كنت تسمح للبرنامج يتحكم في Photoshop: وافق.
- أيقونة Photoshop هتظهر في الـ Dock وهو شغال، وده طبيعي.
- لو Photoshop ما اشتغلش لأي سبب، هيجيلك إشعار، والبرنامج يكمّل بالقص اللي جوّاه.
- لو مش عايز Photoshop يشتغل: «القص والحواف» ← «القص بيتعمل بـ» ← «القص اللي في البرنامج».
- الخصوصية: Photoshop عنده إعداد في Settings ← Image Processing اسمه
  «Select Subject and Remove Background Processing»: لو Cloud، الصورة بتتبعت لسيرفرات
  Adobe عشان تتقص (أدق)، ولو Device بتتقص على الجهاز. البرنامج بيمشي على نفس الإعداد ده.


الربط بـ Lightroom (اختياري)
---------------------------
دوس «ربط بـ Lightroom» في البرنامج. بعدها في شاشة Export بتاعة Lightroom Classic:
Post-Processing ← After Export ← Studio Background
والصور هتطلع بالخلفية الجديدة لوحدها بعد كل export.
لو مش ظاهر في القايمة، اقفل Lightroom وافتحه تاني.

تقدر كمان تسحب صور وترميها على أيقونة «Studio Background.app».


من غير export: Edit In (اختياري)
-------------------------------
عشان تشتغل على الصور وهي جوّه الـ catalog زي Photoshop بالظبط:
١. في Lightroom Classic: Settings (أو Preferences) ← External Editing.
٢. في «Additional External Editor» دوس Choose واختار «Studio Background Edit-In.app»
   من فولدر البرنامج.
٣. File Format: TIFF، Bit Depth: 16 bits، Color Space: sRGB أو Adobe RGB،
   Compression: None أو ZIP.
٤. بعد كده: اختار الصور ← كليك يمين ← Edit In ← Studio Background Edit-In
   ← Edit a Copy with Lightroom Adjustments.
Lightroom بيعمل نسخة TIFF فيها كل تعديلاتك، والبرنامج بيغيّر خلفيتها في نفس الملف،
وهتلاقيها جنب الصورة الأصلية في الـ catalog. اللوجو والمقاسات مش بيتعملوا هنا،
دول بيتعملوا وقت الـ export العادي.


المساحة على الجهاز
------------------
- البرنامج بيحفظ قصة كل صورة مؤقتاً (حوالي ٧ ميجا للصورة) عشان التعديل يبقى سريع.
- الملفات دي بتتمسح لوحدها: لما تقفل البرنامج، ولو ما اتستخدمتش ٣ أيام، ولو زادت عن ١ جيجا.
- البرنامج بيقفل نفسه لو ما حدش استخدمه ٣٠ دقيقة ومفيش شغل شغال.
- فوق في البرنامج زرار «مؤقت» بيوريك المساحة، وتقدر تمسحها منه في أي وقت.
- صورك والـ export ونسخ Lightroom عمرها ما بتتمسح.


لو حاجة ما اشتغلتش
-----------------
افتح «Setup.command» تاني. هيكمّل أي حاجة ناقصة.
