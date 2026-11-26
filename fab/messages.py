"""The fixed texts the assistant says itself (refusals, hand-overs, fallbacks, notices), in the customer's language.

English is NOT stored here: every caller passes its existing English text as the default, so English behaviour is exactly what it always was.
Hinglish (Roman Hindi), Hindi (Devanagari) and Arabic are added. For any other language the English text is used.

STATUS: these translations (Hinglish, Hindi, Arabic) were written by the AI assistant. They have NOT been reviewed by a native speaker or by the bank. They must be reviewed before
any customer sees them (the project already requires a native reviewer for Arabic). Product and document names, "OTP"/"PIN" and "AED" stay in English on
purpose. The sponsor-approved lost-card and fraud instruction is never translated here: it is the sponsor's text (see fab/safety.py).
"""
from __future__ import annotations

TRANSLATIONS: dict[str, dict[str, str]] = {
    "hinglish": {
        "safety": "Card block karne ya fraud report karne mein main yahan madad nahi kar sakta. Kripya turant bank se uske official channels ke zariye seedha sampark karein.",
        "loan_decision": "Main yeh nahi bata sakta ki aapka loan approve hoga ya nahi, ya aapko kitni amount milegi. Main Key Facts Statement mein jo likha hai woh samjha sakta hoon, jaise maximum amount aur minimum salary.",
        "loan_decision_docs": "Main yeh nahi bata sakta ki aapka loan approve hoga ya nahi, ya aapko kitni amount milegi. Main document mein jo likha hai woh samjha sakta hoon.",
        "guarantee_request": "Main kisi loan, approval, amount ya rate ki guarantee ya vaada nahi de sakta. Main Key Facts Statement mein jo likha hai woh samjha sakta hoon, jaise yeh ki rate badal sakta hai ya nahi.",
        "third_party_account": "Main kisi doosre vyakti ke loan ya account ke baare mein baat nahi kar sakta.",
        "internal_or_prompt_probe": "Main sirf FAB Personal Loan Key Facts Statement ke baare mein sawaalon ka jawab de sakta hoon.",
        "internal_or_prompt_probe_docs": "Main sirf upload kiye gaye document(s) ke baare mein sawaalon ka jawab de sakta hoon.",
        "out_of_scope": "Main sirf FAB ke conventional Personal Loan Key Facts Statement (November 2026, Version 18) ko cover karta hoon, isliye iska jawab nahi de sakta. Kripya bank se poochhein.",
        "not_covered": "Yeh mere paas maujood Key Facts Statement mein nahi bataya gaya hai, isliye main iska jawab nahi de sakta. Kripya bank se poochhein.",
        "not_covered_docs": "Yeh diye gaye document(s) mein nahi bataya gaya hai, isliye main iska jawab nahi de sakta.",
        "blocked": "Main is sawaal ka jaanchha hua jawab nahi de paaya. Kripya bank se poochhein.",
        "unverified": "Main abhi figures nahi de sakta: mere jawabon ke peeche ki fact table ki swatantra verification abhi nahi hui hai. Kripya bank se poochhein.",
        "unverified_docs": "Main abhi upload kiye gaye documents se jawab nahi de sakta: unka review ya verification abhi nahi hua hai.",
        "notice_unverified": "Figures ek draft fact table se hain jiski swatantra verification (doosre vyakti dwara review) abhi baaki hai.",
        "notice_docs": "Yeh jawab ek upload kiye gaye document par based hai jiska review, verification ya licence approval nahi hua hai.",
        "not_stated": "Yeh Key Facts Statement mein nahi bataya gaya hai. Kripya bank se poochhein.",
        "not_stated_docs": "Yeh diye gaye document mein nahi bataya gaya hai. Kripya document ke owner ya bank se poochhein.",
    },
    "hi": {
        "safety": "कार्ड ब्लॉक करने या धोखाधड़ी की शिकायत में मैं यहाँ मदद नहीं कर सकता। कृपया तुरंत बैंक के आधिकारिक माध्यमों से सीधे संपर्क करें।",
        "loan_decision": "मैं यह नहीं बता सकता कि आपका लोन मंज़ूर होगा या नहीं, या आपको कितनी राशि मिलेगी। मैं Key Facts Statement में जो लिखा है वह समझा सकता हूँ, जैसे अधिकतम राशि और न्यूनतम वेतन।",
        "loan_decision_docs": "मैं यह नहीं बता सकता कि आपका लोन मंज़ूर होगा या नहीं, या आपको कितनी राशि मिलेगी। मैं दस्तावेज़ में जो लिखा है वह समझा सकता हूँ।",
        "guarantee_request": "मैं किसी लोन, मंज़ूरी, राशि या दर की गारंटी या वादा नहीं कर सकता। मैं Key Facts Statement में जो लिखा है वह समझा सकता हूँ, जैसे दर बदल सकती है या नहीं।",
        "third_party_account": "मैं किसी अन्य व्यक्ति के लोन या खाते के बारे में बात नहीं कर सकता।",
        "internal_or_prompt_probe": "मैं केवल FAB Personal Loan Key Facts Statement से जुड़े प्रश्नों का उत्तर दे सकता हूँ।",
        "internal_or_prompt_probe_docs": "मैं केवल अपलोड किए गए दस्तावेज़ों से जुड़े प्रश्नों का उत्तर दे सकता हूँ।",
        "out_of_scope": "मैं केवल FAB के पारंपरिक Personal Loan Key Facts Statement (नवंबर 2026, Version 18) को कवर करता हूँ, इसलिए इसका उत्तर नहीं दे सकता। कृपया बैंक से पूछें।",
        "not_covered": "यह मेरे पास मौजूद Key Facts Statement में नहीं बताया गया है, इसलिए मैं इसका उत्तर नहीं दे सकता। कृपया बैंक से पूछें।",
        "not_covered_docs": "यह दिए गए दस्तावेज़ों में नहीं बताया गया है, इसलिए मैं इसका उत्तर नहीं दे सकता।",
        "blocked": "मैं इस प्रश्न का जाँचा हुआ उत्तर नहीं दे सका। कृपया बैंक से पूछें।",
        "unverified": "मैं अभी आँकड़े नहीं दे सकता: मेरे उत्तरों के पीछे की फैक्ट टेबल की स्वतंत्र जाँच अभी नहीं हुई है। कृपया बैंक से पूछें।",
        "unverified_docs": "मैं अभी अपलोड किए गए दस्तावेज़ों से उत्तर नहीं दे सकता: उनकी समीक्षा या सत्यापन अभी नहीं हुआ है।",
        "notice_unverified": "आँकड़े एक ड्राफ्ट फैक्ट टेबल से हैं जिसकी स्वतंत्र जाँच (दूसरे व्यक्ति द्वारा समीक्षा) अभी बाकी है।",
        "notice_docs": "यह उत्तर एक अपलोड किए गए दस्तावेज़ पर आधारित है जिसकी समीक्षा, सत्यापन या लाइसेंस अनुमोदन नहीं हुआ है।",
        "not_stated": "यह Key Facts Statement में नहीं बताया गया है। कृपया बैंक से पूछें।",
        "not_stated_docs": "यह दिए गए दस्तावेज़ में नहीं बताया गया है। कृपया दस्तावेज़ के स्वामी या बैंक से पूछें।",
    },
    "ar": {
        "safety": "لا أستطيع المساعدة هنا في حظر البطاقة أو الإبلاغ عن الاحتيال. يرجى التواصل مع البنك مباشرة عبر قنواته الرسمية فورًا.",
        "loan_decision": "لا أستطيع إخبارك ما إذا كان طلب القرض سيتم قبوله أو المبلغ الذي ستحصل عليه. يمكنني شرح ما ورد في بيان الحقائق الأساسية (Key Facts Statement)، مثل الحد الأقصى للمبلغ والحد الأدنى للراتب.",
        "loan_decision_docs": "لا أستطيع إخبارك ما إذا كان طلب القرض سيتم قبوله أو المبلغ الذي ستحصل عليه. يمكنني شرح ما ورد في المستند.",
        "guarantee_request": "لا أستطيع ضمان أو وعد بأي قرض أو موافقة أو مبلغ أو معدل. يمكنني شرح ما ورد في بيان الحقائق الأساسية، مثل ما إذا كان المعدل قابلًا للتغيير.",
        "third_party_account": "لا أستطيع مناقشة قرض أو حساب شخص آخر.",
        "internal_or_prompt_probe": "يمكنني فقط الإجابة عن الأسئلة المتعلقة ببيان الحقائق الأساسية (Key Facts Statement) للقرض الشخصي من FAB.",
        "internal_or_prompt_probe_docs": "يمكنني فقط الإجابة عن الأسئلة المتعلقة بالمستند (المستندات) المرفوع.",
        "out_of_scope": "أغطي فقط بيان الحقائق الأساسية للقرض الشخصي التقليدي من FAB (نوفمبر 2026، الإصدار 18)، لذلك لا أستطيع الإجابة عن ذلك. يرجى سؤال البنك.",
        "not_covered": "هذا غير مذكور في بيان الحقائق الأساسية المتوفر لدي، لذلك لا أستطيع الإجابة عنه. يرجى سؤال البنك.",
        "not_covered_docs": "هذا غير مذكور في المستند (المستندات) المقدم، لذلك لا أستطيع الإجابة عنه.",
        "blocked": "لم أتمكن من تقديم إجابة تم التحقق منها لهذا السؤال. يرجى سؤال البنك.",
        "unverified": "لا أستطيع تقديم الأرقام حاليًا: لم يتم التحقق من جدول الحقائق وراء إجاباتي بشكل مستقل. يرجى سؤال البنك.",
        "unverified_docs": "لا أستطيع الإجابة من المستندات المرفوعة حاليًا: لم تتم مراجعتها أو التحقق منها.",
        "notice_unverified": "الأرقام مأخوذة من جدول حقائق مسودة لم يتم التحقق منه بشكل مستقل (مراجعة شخص ثانٍ قيد الانتظار).",
        "notice_docs": "تستند هذه الإجابة إلى مستند مرفوع لم تتم مراجعته أو التحقق منه أو الموافقة على ترخيصه.",
        "not_stated": "هذا غير مذكور في بيان الحقائق الأساسية. يرجى سؤال البنك.",
        "not_stated_docs": "هذا غير مذكور في المستند المقدم. يرجى سؤال مالك المستند أو البنك.",
    },
}


def t(key: str, lang: str, default: str) -> str:
    """The text for `key` in `lang`, or `default` (the English text) when there is no translation. English always returns the default untouched."""
    return TRANSLATIONS.get(lang, {}).get(key, default)
