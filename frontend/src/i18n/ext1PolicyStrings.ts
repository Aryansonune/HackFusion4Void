/** Dedicated Extension 1 citizen-facing localization dictionary (all 6 app-supported locales). */

import type { SupportedLocale } from './types.ts'

export interface Ext1PolicyCopy {
  followUpHeading: string
  followUpLead: string
  followUpFormAriaLabel: string
  selectPlaceholder: string
  booleanYes: string
  booleanNo: string
  followUpMinOneError: string
  followUpSavedComplete: string
  followUpSavedPartial: string
  followUpSaveFailed: string
  followUpSubmit: string
  followUpSaving: string
  slaSnapshotLabel: string
  slaSnapshotNoVersionLabel: string
  slaLegacyLabel: string
  slaRemainingPrefix: string
  slaOverduePrefix: string
  slaClockAriaLabel: string
}

export type Ext1PolicyKey = keyof Ext1PolicyCopy

const EN: Ext1PolicyCopy = {
  followUpHeading: 'Additional details requested (Policy {{version}})',
  followUpLead:
    'Please provide the remaining required details below so officers can process your case.',
  followUpFormAriaLabel: 'Additional policy details form',
  selectPlaceholder: 'Select...',
  booleanYes: 'Yes',
  booleanNo: 'No',
  followUpMinOneError: 'Please enter at least one requested field.',
  followUpSavedComplete: 'All requested details saved.',
  followUpSavedPartial: 'Details saved. Remaining fields still needed.',
  followUpSaveFailed: 'Failed to save details.',
  followUpSubmit: 'Submit additional details',
  followUpSaving: 'Saving…',
  slaSnapshotLabel: 'Effective policy snapshot ({{version}}) · {{days}}-day SLA',
  slaSnapshotNoVersionLabel: 'Effective policy snapshot · {{days}}-day SLA',
  slaLegacyLabel: 'Submission baseline · {{days}}-day SLA',
  slaRemainingPrefix: 'Remaining: ',
  slaOverduePrefix: 'Overdue by ',
  slaClockAriaLabel: 'Service deadline status',
}

const HI: Ext1PolicyCopy = {
  followUpHeading: 'अतिरिक्त जानकारी आवश्यक (नीति {{version}})',
  followUpLead: 'कृपया नीचे शेष आवश्यक विवरण भरें ताकि अधिकारी आपकी शिकायत पर कार्रवाई कर सकें।',
  followUpFormAriaLabel: 'अतिरिक्त नीति विवरण फ़ॉर्म',
  selectPlaceholder: 'चुनें...',
  booleanYes: 'हाँ',
  booleanNo: 'नहीं',
  followUpMinOneError: 'कृपया कम से कम एक आवश्यक फ़ील्ड भरें।',
  followUpSavedComplete: 'सभी आवश्यक विवरण सहेज लिए गए हैं।',
  followUpSavedPartial: 'विवरण सहेजे गए। शेष फ़ील्ड अभी भी आवश्यक हैं।',
  followUpSaveFailed: 'विवरण सहेजने में विफल।',
  followUpSubmit: 'अतिरिक्त विवरण जमा करें',
  followUpSaving: 'सहेजा जा रहा है…',
  slaSnapshotLabel: 'प्रभावी नीति स्नैपशॉट ({{version}}) · {{days}}-दिन की समय सीमा',
  slaSnapshotNoVersionLabel: 'प्रभावी नीति स्नैपशॉट · {{days}}-दिन की समय सीमा',
  slaLegacyLabel: 'दर्ज करने के समय की समय सीमा · {{days}}-दिन की SLA',
  slaRemainingPrefix: 'शेष समय: ',
  slaOverduePrefix: 'विलंब: ',
  slaClockAriaLabel: 'सेवा समय सीमा स्थिति',
}

const MR: Ext1PolicyCopy = {
  followUpHeading: 'अतिरिक्त माहिती आवश्यक (धोरण {{version}})',
  followUpLead: 'कृपया खालील उर्वरित आवश्यक तपशील द्या जेणेकरून अधिकारी तुमच्या तक्रारीवर कार्यवाही करू शकतील.',
  followUpFormAriaLabel: 'अतिरिक्त धोरण तपशील फॉर्म',
  selectPlaceholder: 'निवडा...',
  booleanYes: 'होय',
  booleanNo: 'नाही',
  followUpMinOneError: 'कृपया किमान एक आवश्यक माहिती भरा.',
  followUpSavedComplete: 'सर्व आवश्यक तपशील जतन केले आहेत.',
  followUpSavedPartial: 'तपशील जतन केले. उर्वरित माहिती अजून आवश्यक आहे.',
  followUpSaveFailed: 'तपशील जतन करता आले नाहीत.',
  followUpSubmit: 'अतिरिक्त तपशील सादर करा',
  followUpSaving: 'जतन होत आहे…',
  slaSnapshotLabel: 'प्रभावी धोरण स्नॅपशॉट ({{version}}) · {{days}}-दिवसांची मुदत',
  slaSnapshotNoVersionLabel: 'प्रभावी धोरण स्नॅपशॉट · {{days}}-दिवसांची मुदत',
  slaLegacyLabel: 'नोंदणीवेळची मूळ मुदत · {{days}}-दिवसांची SLA',
  slaRemainingPrefix: 'उर्वरित वेळ: ',
  slaOverduePrefix: 'उशीर: ',
  slaClockAriaLabel: 'सेवा मुदतीची स्थिती',
}

const HI_LATN: Ext1PolicyCopy = {
  followUpHeading: 'Aur jaankari chahiye (Policy {{version}})',
  followUpLead: 'Kripya neeche baaki zaroori details dein taaki officer aapke case par kaam kar sakein.',
  followUpFormAriaLabel: 'Additional policy details form',
  selectPlaceholder: 'Chunein...',
  booleanYes: 'Haan',
  booleanNo: 'Nahi',
  followUpMinOneError: 'Kripya kam se kam ek requested field bharein.',
  followUpSavedComplete: 'Saari maangi gayi details save ho gayi hain.',
  followUpSavedPartial: 'Details save ho gayi. Baaki fields abhi bhi zaroori hain.',
  followUpSaveFailed: 'Details save nahi ho payi.',
  followUpSubmit: 'Additional details submit karein',
  followUpSaving: 'Save ho raha hai…',
  slaSnapshotLabel: 'Active policy snapshot ({{version}}) · {{days}}-din ki SLA',
  slaSnapshotNoVersionLabel: 'Active policy snapshot · {{days}}-din ki SLA',
  slaLegacyLabel: 'Complaint submit ke waqt ki baseline · {{days}}-din ki SLA',
  slaRemainingPrefix: 'Bacha hua samay: ',
  slaOverduePrefix: 'Late ho chuka: ',
  slaClockAriaLabel: 'SLA deadline ki sthiti',
}

const GU: Ext1PolicyCopy = {
  followUpHeading: 'વધારાની વિગતો જરૂરી છે (નીતિ {{version}})',
  followUpLead: 'કૃપા કરીને નીચેની બાકીની જરૂરી વિગતો આપો જેથી અધિકારીઓ તમારી ફરિયાદ પર કાર્યવાહી કરી શકે.',
  followUpFormAriaLabel: 'વધારાની નીતિ વિગતો ફોર્મ',
  selectPlaceholder: 'પસંદ કરો...',
  booleanYes: 'હા',
  booleanNo: 'ના',
  followUpMinOneError: 'કૃપા કરીને ઓછામાં ઓછી એક જરૂરી વિગત દાખલ કરો.',
  followUpSavedComplete: 'બધી જરૂરી વિગતો સાચવવામાં આવી છે.',
  followUpSavedPartial: 'વિગતો સાચવાઈ. બાકીની વિગતો હજુ જરૂરી છે.',
  followUpSaveFailed: 'વિગતો સાચવવામાં નિષ્ફળ.',
  followUpSubmit: 'વધારાની વિગતો સબમિટ કરો',
  followUpSaving: 'સાચવાઈ રહ્યું છે…',
  slaSnapshotLabel: 'અસરકારક નીતિ સ્નેપશોટ ({{version}}) · {{days}}-દિવસની SLA',
  slaSnapshotNoVersionLabel: 'અસરકારક નીતિ સ્નેપશોટ · {{days}}-દિવસની SLA',
  slaLegacyLabel: 'ફરિયાદ નોંધણી સમયની મૂળ મર્યાદા · {{days}}-દિવસની SLA',
  slaRemainingPrefix: 'બાકી સમય: ',
  slaOverduePrefix: 'વિલંબ: ',
  slaClockAriaLabel: 'સેવા સમયમર્યાદાની સ્થિતિ',
}

const UR: Ext1PolicyCopy = {
  followUpHeading: 'مزید تفصیلات درکار ہیں (پالیسی {{version}})',
  followUpLead: 'براہ کرم نیچے باقی مطلوبہ تفصیلات فراہم کریں تاکہ افسران آپ کی شکایت پر کارروائی کر سکیں۔',
  followUpFormAriaLabel: 'اضافی پالیسی تفصیلات فارم',
  selectPlaceholder: 'منتخب کریں...',
  booleanYes: 'ہاں',
  booleanNo: 'نہیں',
  followUpMinOneError: 'براہ کرم کم از کم ایک مطلوبہ خانہ پر کریں۔',
  followUpSavedComplete: 'تمام مطلوبہ تفصیلات محفوظ ہو گئیں۔',
  followUpSavedPartial: 'تفصیلات محفوظ ہو گئیں۔ باقی خانے ابھی درکار ہیں۔',
  followUpSaveFailed: 'تفصیلات محفوظ کرنے میں ناکامی۔',
  followUpSubmit: 'مزید تفصیلات جمع کریں',
  followUpSaving: 'محفوظ کیا جا رہا ہے…',
  slaSnapshotLabel: 'مؤثر پالیسی اسنیپ شاٹ ({{version}}) · {{days}} دن کی SLA',
  slaSnapshotNoVersionLabel: 'مؤثر پالیسی اسنیپ شاٹ · {{days}} دن کی SLA',
  slaLegacyLabel: 'جمع کرانے کے وقت کی اصل حد · {{days}} دن کی SLA',
  slaRemainingPrefix: 'باقی وقت: ',
  slaOverduePrefix: 'تاخیر: ',
  slaClockAriaLabel: 'سروس ڈیڈ لائن کی حیثیت',
}

export const EXT1_POLICY_STRINGS: Record<SupportedLocale, Ext1PolicyCopy> = {
  en: EN,
  hi: HI,
  mr: MR,
  'hi-Latn': HI_LATN,
  gu: GU,
  ur: UR,
}

export function normalizeExt1Locale(rawLocale?: string | null): SupportedLocale {
  if (!rawLocale) return 'en'
  const cleaned = rawLocale.trim()
  if (cleaned === 'hi-Latn' || cleaned.toLowerCase() === 'hi-latn') return 'hi-Latn'
  const base = cleaned.slice(0, 2).toLowerCase()
  if (base === 'hi' || base === 'mr' || base === 'gu' || base === 'ur' || base === 'en') {
    return base
  }
  return 'en'
}

export function resolveExt1String(
  rawLocale: string | null | undefined,
  key: Ext1PolicyKey,
  params?: Record<string, string | number>,
): string {
  const locale = normalizeExt1Locale(rawLocale)
  const template = EXT1_POLICY_STRINGS[locale]?.[key] ?? EXT1_POLICY_STRINGS.en[key] ?? key
  if (!params) return template
  return template.replace(/\{\{(\w+)\}\}/g, (_match, token: string) =>
    token in params ? String(params[token]) : `{{${token}}}`,
  )
}
