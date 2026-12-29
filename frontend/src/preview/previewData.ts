export type LangCode = 'en' | 'hi' | 'mr'

export type ScreenId =
  | 'landing'
  | 'login'
  | 'citizen-home'
  | 'register'
  | 'result'
  | 'tracking'
  | 'officer-dash'
  | 'case-review'
  | 'sla-comm'

export const I18N: Record<
  LangCode,
  {
    brand: string
    navHome: string
    navLogin: string
    navCitizen: string
    navRegister: string
    navTrack: string
    navOfficer: string
    heroTitle: string
    heroSub: string
    registerCta: string
    trackCta: string
    recentTitle: string
    step1: string
    step2: string
    step3: string
    step4: string
    next: string
    back: string
    submit: string
    descLabel: string
    locationLabel: string
    useCurrentLoc: string
    validationShort: string
    statusPending: string
    statusInProgress: string
    statusResolved: string
  }
> = {
  en: {
    brand: 'JanSetu · HackFusion 4.0',
    navHome: 'Landing',
    navLogin: 'Login',
    navCitizen: 'Citizen Home',
    navRegister: '4-Step Register',
    navTrack: 'Tracking',
    navOfficer: 'Officer Desk',
    heroTitle: 'Report civic issues simply. Track every step openly.',
    heroSub:
      'Accessible trilingual grievance redressal with SLA accountability and human-reviewed AI support.',
    registerCta: 'Register Grievance',
    trackCta: 'Track Grievance',
    recentTitle: 'Your Recent Grievances',
    step1: 'Category',
    step2: 'Details & Map',
    step3: 'Photo',
    step4: 'Review',
    next: 'Next Step',
    back: 'Back',
    submit: 'Confirm & Submit',
    descLabel: 'Describe your issue (user text is never auto-translated)',
    locationLabel: 'Select location on map',
    useCurrentLoc: 'Use Current Location',
    validationShort: 'Please enter at least 10 characters.',
    statusPending: 'Pending',
    statusInProgress: 'In Progress',
    statusResolved: 'Resolved',
  },
  hi: {
    brand: 'जनसेतु · HackFusion 4.0',
    navHome: 'मुख्य पृष्ठ',
    navLogin: 'लॉगिन',
    navCitizen: 'नागरिक होम',
    navRegister: '4-चरणीय शिकायत',
    navTrack: 'ट्रैकिंग',
    navOfficer: 'अधिकारी डेस्क',
    heroTitle: 'नागरिक समस्या आसानी से दर्ज करें। हर चरण की स्थिति देखें।',
    heroSub:
      'अंग्रेज़ी, हिंदी और मराठी में सुलभ शिकायत निवारण, समय-सीमा (SLA) और अधिकारी समीक्षा के साथ।',
    registerCta: 'शिकायत दर्ज करें',
    trackCta: 'स्थिति ट्रैक करें',
    recentTitle: 'आपकी हालिया शिकायतें',
    step1: 'श्रेणी',
    step2: 'विवरण व नक्शा',
    step3: 'फ़ोटो',
    step4: 'समीक्षा',
    next: 'अगला चरण',
    back: 'पीछे',
    submit: 'पुष्टि करें व भेजें',
    descLabel: 'समस्या का विवरण लिखें (उपयोगकर्ता का पाठ अनुवादित नहीं होता)',
    locationLabel: 'नक्शे पर स्थान चुनें',
    useCurrentLoc: 'वर्तमान स्थान चुनें',
    validationShort: 'कृपया कम से कम 10 अक्षर दर्ज करें।',
    statusPending: 'लंबित',
    statusInProgress: 'प्रगति पर',
    statusResolved: 'निस्तारित',
  },
  mr: {
    brand: 'जनसेतू · HackFusion 4.0',
    navHome: 'मुख्यपृष्ठ',
    navLogin: 'लॉगिन',
    navCitizen: 'नागरिक होम',
    navRegister: '4-टप्पे तक्रार',
    navTrack: 'ट्रॅकिंग',
    navOfficer: 'अधिकारी डेस्क',
    heroTitle: 'नागरी तक्रार सहज नोंदवा. प्रत्येक टप्पा पारदर्शकपणे पहा.',
    heroSub:
      'इंग्रजी, हिंदी आणि मराठीत तक्रार निवारण, SLA कालमर्यादा आणि मानवी अधिकारी पुनरावलोकनासह.',
    registerCta: 'तक्रार नोंदवा',
    trackCta: 'स्थिती तपासा',
    recentTitle: 'तुमच्या अलीकडील तक्रारी',
    step1: 'प्रकार',
    step2: 'तपशील व नकाशा',
    step3: 'फोटो',
    step4: 'पुनरावलोकन',
    next: 'पुढील टप्पा',
    back: 'मागे',
    submit: 'निश्चित करा व पाठवा',
    descLabel: 'तक्रारीचा तपशील लिहा (वापरकर्त्याचा मजकूर भाषांतरित होत नाही)',
    locationLabel: 'नकाशावर ठिकाण निवडा',
    useCurrentLoc: 'सध्याचे ठिकाण वापरा',
    validationShort: 'कृपया किमान १० अक्षरे लिहा.',
    statusPending: 'प्रलंबित',
    statusInProgress: 'प्रगतीपथावर',
    statusResolved: 'निराकरण झाले',
  },
}

export const MAP_PINS = [
  { id: 'pin-1', label: 'Ward 4 Water Tank', address: 'Shivaji Nagar, Ward 4, Nanded', x: 24, y: 34, state: 'pending' as const },
  { id: 'pin-2', label: 'Station Rd Junction', address: 'Station Road, Nanded Central', x: 56, y: 58, state: 'progress' as const },
  { id: 'pin-3', label: 'Market Electric Pole', address: 'Main Market, Ward 2, Nanded', x: 78, y: 28, state: 'resolved' as const },
]

export const SAMPLE_QUEUE = [
  { id: '#HG-2026-041', title: 'Low water pressure in Ward 4', dept: 'D002 Water', priority: 'P1', status: 'BREACHED', sla: 'Overdue 4.5h' },
  { id: '#HG-2026-048', title: 'Road pothole near Station Rd', dept: 'D001 Roads', priority: 'P2', status: 'AT_RISK', sla: '6.2h left' },
  { id: '#HG-2026-052', title: 'Streetlight outage Ward 2', dept: 'D003 Power', priority: 'P2', status: 'RESOLVED', sla: 'Closed' },
]
