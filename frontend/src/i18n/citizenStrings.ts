export type CitizenUiLang = 'en' | 'hi' | 'mr'

export interface CitizenDictionary {
  portalTitle: string
  signOut: string
  navHome: string
  navRegister: string
  navTrack: string
  navConversational: string
  homeHeading: string
  homeIntro: string
  registerPrimary: string
  trackSecondary: string
  recentHeading: string
  recentEmptyTitle: string
  recentEmptyDesc: string
  recentErrorTitle: string
  retry: string
  stepLabels: [string, string, string, string]
  step1Heading: string
  step1Helper: string
  step1Error: string
  step2Heading: string
  step2Helper: string
  titleLabel: string
  titlePlaceholder: string
  descLabel: string
  descPlaceholder: string
  talukaLabel: string
  talukaPlaceholder: string
  localityLabel: string
  localityPlaceholder: string
  charCount: string
  valTitleMin: string
  valDescMin: string
  valLocationReq: string
  step3Heading: string
  step3Optional: string
  step3Helper: string
  uploadAudioBtn: string
  uploadingAudio: string
  uploadSuccessNote: string
  step4Heading: string
  step4Helper: string
  confirmCheckbox: string
  submitGrievance: string
  submitting: string
  back: string
  next: string
  editStep: string
  resultHeading: string
  resultSubheading: string
  trackingIdLabel: string
  submittedAtLabel: string
  departmentLabel: string
  slaLabel: string
  nextStepsHeading: string
  nextStepsText: string
  copyId: string
  copiedId: string
  trackThisGrievance: string
  returnHome: string
  trackingHeading: string
  trackingSearchPlaceholder: string
  trackingSearchBtn: string
  trackingNotFoundTitle: string
  trackingNotFoundDesc: string
  trackingTimelineHeading: string
  trackingNoHistory: string
  trackingDetailsToggle: string
  trackingCommsHeading: string
  trackingNoComms: string
}

export const CITIZEN_STRINGS: Record<CitizenUiLang, CitizenDictionary> = {
  en: {
    portalTitle: 'Citizen Grievance Portal',
    signOut: 'Sign Out',
    navHome: 'Home',
    navRegister: 'Register',
    navTrack: 'Track',
    navConversational: 'Conversational Intake',
    homeHeading: 'Report and track civic grievances.',
    homeIntro:
      'Submit a new grievance in four guided steps or check live progress using your grievance ID.',
    registerPrimary: 'Register a Grievance',
    trackSecondary: 'Track Grievance',
    recentHeading: 'Recent Grievances',
    recentEmptyTitle: 'No grievances submitted yet',
    recentEmptyDesc: 'When you register a grievance, it will appear here with its live status.',
    recentErrorTitle: 'Could not load your grievances',
    retry: 'Retry',
    stepLabels: ['Category', 'Details', 'Evidence (Optional)', 'Review & Submit'],
    step1Heading: 'Choose a grievance category',
    step1Helper: 'Select the category that best matches your issue.',
    step1Error: 'Please select a category to continue.',
    step2Heading: 'Describe your grievance and location',
    step2Helper: 'Your own words and address are preserved exactly as entered.',
    titleLabel: 'Short Title',
    titlePlaceholder: 'e.g., Irregular water supply in Ward 4',
    descLabel: 'Complaint Details',
    descPlaceholder: 'Describe what happened, since when, and any landmarks nearby.',
    talukaLabel: 'Taluka / Block',
    talukaPlaceholder: 'e.g., Nanded',
    localityLabel: 'Village / Locality',
    localityPlaceholder: 'e.g., Shivaji Nagar, Ward 4',
    charCount: 'characters',
    valTitleMin: 'Please enter a title of at least 5 characters.',
    valDescMin: 'Please enter at least 15 characters describing the issue.',
    valLocationReq: 'Please provide both Taluka and Village/Locality.',
    step3Heading: 'Voice evidence upload (optional)',
    step3Optional: 'Optional step — you can skip directly to Review & Submit.',
    step3Helper:
      'If you have an audio recording (WAV, MP3, OGG, WebM, M4A, FLAC, or AAC, max 5 MB), upload it to transcribe and attach to your draft.',
    uploadAudioBtn: 'Upload Audio Evidence',
    uploadingAudio: 'Uploading audio…',
    uploadSuccessNote: 'Audio uploaded and attached to your draft.',
    step4Heading: 'Review and confirm submission',
    step4Helper: 'Check your details carefully. Nothing is submitted until you confirm below.',
    confirmCheckbox: 'I confirm these grievance details are accurate and ready to submit.',
    submitGrievance: 'Confirm & Submit Grievance',
    submitting: 'Submitting…',
    back: 'Back',
    next: 'Next Step',
    editStep: 'Edit',
    resultHeading: 'Grievance submitted',
    resultSubheading: 'Your grievance has been recorded and assigned an official tracking ID.',
    trackingIdLabel: 'Grievance ID',
    submittedAtLabel: 'Submitted on',
    departmentLabel: 'Responsible Department',
    slaLabel: 'Policy SLA',
    nextStepsHeading: 'What happens next',
    nextStepsText:
      'Your grievance is routed to the responsible department for officer review. Use your Grievance ID to track status updates and official communications.',
    copyId: 'Copy Grievance ID',
    copiedId: 'Copied',
    trackThisGrievance: 'Track this Grievance',
    returnHome: 'Return to Home',
    trackingHeading: 'Track a grievance',
    trackingSearchPlaceholder: 'Enter Grievance ID',
    trackingSearchBtn: 'Search',
    trackingNotFoundTitle: 'Grievance not found',
    trackingNotFoundDesc: 'Check the Grievance ID and try again.',
    trackingTimelineHeading: 'Status Timeline',
    trackingNoHistory: 'No status history events recorded yet.',
    trackingDetailsToggle: 'Additional Grievance Details',
    trackingCommsHeading: 'Official Updates',
    trackingNoComms: 'No official citizen updates published yet.',
  },
  hi: {
    portalTitle: 'नागरिक शिकायत पोर्टल',
    signOut: 'साइन आउट',
    navHome: 'होम',
    navRegister: 'शिकायत दर्ज करें',
    navTrack: 'ट्रैक करें',
    navConversational: 'संवादात्मक ड्राफ्ट',
    homeHeading: 'नागरिक शिकायत दर्ज करें और स्थिति देखें।',
    homeIntro:
      'चार सरल चरणों में नई शिकायत दर्ज करें या अपनी शिकायत आईडी से स्थिति ट्रैक करें।',
    registerPrimary: 'नई शिकायत दर्ज करें',
    trackSecondary: 'शिकायत ट्रैक करें',
    recentHeading: 'आपकी हालिया शिकायतें',
    recentEmptyTitle: 'अभी कोई शिकायत दर्ज नहीं है',
    recentEmptyDesc: 'शिकायत दर्ज करने के बाद वह यहाँ अपनी ताज़ा स्थिति के साथ दिखेगी।',
    recentErrorTitle: 'आपकी शिकायतें लोड नहीं हो सकीं',
    retry: 'पुनः प्रयास करें',
    stepLabels: ['श्रेणी', 'विवरण', 'साक्ष्य (वैकल्पिक)', 'समीक्षा और सबमिट'],
    step1Heading: 'शिकायत की श्रेणी चुनें',
    step1Helper: 'अपनी समस्या से संबंधित उपयुक्त श्रेणी चुनें।',
    step1Error: 'आगे बढ़ने के लिए कृपया एक श्रेणी चुनें।',
    step2Heading: 'समस्या और स्थान का विवरण लिखें',
    step2Helper: 'आपके द्वारा लिखा गया विवरण और पता ज्यों का त्यों सुरक्षित रहता है।',
    titleLabel: 'संक्षिप्त शीर्षक',
    titlePlaceholder: 'जैसे: वार्ड 4 में अनियमित पानी की आपूर्ति',
    descLabel: 'शिकायत का विवरण',
    descPlaceholder: 'समस्या कब से है और आस-पास के प्रमुख स्थान लिखें।',
    talukaLabel: 'तालुका / ब्लॉक',
    talukaPlaceholder: 'जैसे: नांदेड़',
    localityLabel: 'गाँव / मोहल्ला',
    localityPlaceholder: 'जैसे: शिवाजी नगर, वार्ड 4',
    charCount: 'अक्षर',
    valTitleMin: 'कृपया कम से कम 5 अक्षरों का शीर्षक लिखें।',
    valDescMin: 'कृपया समस्या का कम से कम 15 अक्षरों में विवरण लिखें।',
    valLocationReq: 'कृपया तालुका और गाँव/मोहल्ला दोनों भरें।',
    step3Heading: 'वॉइस साक्ष्य अपलोड (वैकल्पिक)',
    step3Optional: 'यह चरण वैकल्पिक है — आप सीधे समीक्षा पर जा सकते हैं।',
    step3Helper:
      'यदि आपके पास ऑडियो रिकॉर्डिंग (WAV, MP3, OGG, WebM, M4A, FLAC, या AAC, अधिकतम 5 MB) है, तो उसे अपलोड करें।',
    uploadAudioBtn: 'ऑडियो अपलोड करें',
    uploadingAudio: 'ऑडियो अपलोड हो रहा है…',
    uploadSuccessNote: 'ऑडियो अपलोड होकर आपके ड्राफ्ट से जुड़ गया है।',
    step4Heading: 'समीक्षा करें और पुष्टि करें',
    step4Helper: 'नीचे पुष्टि करने से पहले अपने विवरण ध्यान से जाँच लें।',
    confirmCheckbox: 'मैं पुष्टि करता/करती हूँ कि यह विवरण सही है और सबमिट करने के लिए तैयार है।',
    submitGrievance: 'पुष्टि करें और सबमिट करें',
    submitting: 'सबमिट हो रहा है…',
    back: 'पीछे',
    next: 'अगला चरण',
    editStep: 'संपादित करें',
    resultHeading: 'शिकायत सफलतापूर्वक दर्ज हुई',
    resultSubheading: 'आपकी शिकायत दर्ज कर ली गई है और ट्रैकिंग आईडी जारी की गई है।',
    trackingIdLabel: 'शिकायत आईडी',
    submittedAtLabel: 'दर्ज करने का समय',
    departmentLabel: 'संबंधित विभाग',
    slaLabel: 'निर्धारित समय-सीमा (SLA)',
    nextStepsHeading: 'आगे क्या होगा',
    nextStepsText:
      'आपकी शिकायत अधिकारी की समीक्षा के लिए संबंधित विभाग को भेज दी गई है। स्थिति देखने के लिए अपनी शिकायत आईडी का उपयोग करें।',
    copyId: 'शिकायत आईडी कॉपी करें',
    copiedId: 'कॉपी हो गया',
    trackThisGrievance: 'इस शिकायत को ट्रैक करें',
    returnHome: 'होम पर लौटें',
    trackingHeading: 'शिकायत ट्रैक करें',
    trackingSearchPlaceholder: 'शिकायत आईडी दर्ज करें',
    trackingSearchBtn: 'खोजें',
    trackingNotFoundTitle: 'शिकायत नहीं मिली',
    trackingNotFoundDesc: 'कृपया शिकायत आईडी जाँचें और पुनः प्रयास करें।',
    trackingTimelineHeading: 'स्थिति समयरेखा',
    trackingNoHistory: 'अभी कोई स्थिति अपडेट उपलब्ध नहीं है।',
    trackingDetailsToggle: 'अतिरिक्त शिकायत विवरण',
    trackingCommsHeading: 'आधिकारिक अपडेट',
    trackingNoComms: 'अभी कोई आधिकारिक अपडेट प्रकाशित नहीं हुआ है।',
  },
  mr: {
    portalTitle: 'नागरिक तक्रार पोर्टल',
    signOut: 'साइन आउट',
    navHome: 'होम',
    navRegister: 'तक्रार नोंदवा',
    navTrack: 'ट्रॅक करा',
    navConversational: 'संवादात्मक मसुदा',
    homeHeading: 'नागरी तक्रार नोंदवा आणि स्थिती पहा.',
    homeIntro:
      'चार सोप्या टप्प्यांत नवीन तक्रार नोंदवा किंवा तुमच्या तक्रार आयडीने स्थिती तपासा.',
    registerPrimary: 'नवीन तक्रार नोंदवा',
    trackSecondary: 'तक्रार ट्रॅक करा',
    recentHeading: 'तुमच्या अलीकडील तक्रारी',
    recentEmptyTitle: 'अद्याप कोणतीही तक्रार नोंदवलेली नाही',
    recentEmptyDesc: 'तुम्ही तक्रार नोंदवल्यावर ती येथे ताज्या स्थितीसह दिसेल.',
    recentErrorTitle: 'तुमच्या तक्रारी लोड होऊ शकल्या नाहीत',
    retry: 'पुन्हा प्रयत्न करा',
    stepLabels: ['प्रकार', 'तपशील', 'पुरावा (ऐच्छिक)', 'पुनरावलोकन आणि सबमिट'],
    step1Heading: 'तक्रारीचा प्रकार निवडा',
    step1Helper: 'तुमच्या समस्येशी जुळणारा योग्य प्रकार निवडा.',
    step1Error: 'पुढे जाण्यासाठी कृपया तक्रारीचा प्रकार निवडा.',
    step2Heading: 'तक्रारीचा तपशील आणि ठिकाण लिहा',
    step2Helper: 'तुम्ही लिहिलेला मजकूर आणि पत्ता जसाच्या तसा जतन केला जातो.',
    titleLabel: 'संक्षिप्त शीर्षक',
    titlePlaceholder: 'उदा., प्रभाग ४ मध्ये अनियमित पाणीपुरवठा',
    descLabel: 'तक्रारीचा तपशील',
    descPlaceholder: 'समस्या कधीपासून आहे आणि जवळची खूण लिहा.',
    talukaLabel: 'तालुका / विभाग',
    talukaPlaceholder: 'उदा., नांदेड',
    localityLabel: 'गाव / परिसर',
    localityPlaceholder: 'उदा., शिवाजी नगर, प्रभाग ४',
    charCount: 'अक्षरे',
    valTitleMin: 'कृपया किमान ५ अक्षरांचे शीर्षक लिहा.',
    valDescMin: 'कृपया किमान १५ अक्षरांत तक्रारीचा तपशील लिहा.',
    valLocationReq: 'कृपया तालुका आणि गाव/परिसर दोन्ही भरा.',
    step3Heading: 'ऑडिओ पुरावा अपलोड (ऐच्छिक)',
    step3Optional: 'हा टप्पा ऐच्छिक आहे — तुम्ही थेट पुनरावलोकनाकडे जाऊ शकता.',
    step3Helper:
      'तुमच्याकडे ऑडिओ रेकॉर्डिंग (WAV, MP3, OGG, WebM, M4A, FLAC किंवा AAC, कमाल 5 MB) असल्यास ती अपलोड करा.',
    uploadAudioBtn: 'ऑडिओ अपलोड करा',
    uploadingAudio: 'ऑडिओ अपलोड होत आहे…',
    uploadSuccessNote: 'ऑडिओ अपलोड झाला असून तुमच्या मसुद्याला जोडला आहे.',
    step4Heading: 'तपशील तपासा आणि निश्चित करा',
    step4Helper: 'खाली निश्चित करण्यापूर्वी तुमचा सर्व तपशील काळजीपूर्वक तपासा.',
    confirmCheckbox: 'मी निश्चित करतो/करते की दिलेला तपशील अचूक असून सबमिट करण्यासाठी तयार आहे.',
    submitGrievance: 'निश्चित करा आणि सबमिट करा',
    submitting: 'सबमिट होत आहे…',
    back: 'मागे',
    next: 'पुढील टप्पा',
    editStep: 'बदला',
    resultHeading: 'तक्रार यशस्वीरित्या नोंदवली',
    resultSubheading: 'तुमची तक्रार नोंदवली गेली असून अधिकृत ट्रॅकिंग आयडी दिला आहे.',
    trackingIdLabel: 'तक्रार आयडी',
    submittedAtLabel: 'नोंदवण्याची वेळ',
    departmentLabel: 'संबंधित विभाग',
    slaLabel: 'धोरण SLA',
    nextStepsHeading: 'पुढे काय होईल',
    nextStepsText:
      'तुमची तक्रार अधिकाऱ्यांच्या पुनरावलोकनासाठी संबंधित विभागाकडे पाठवली आहे. स्थिती पाहण्यासाठी तक्रार आयडी वापरा.',
    copyId: 'तक्रार आयडी कॉपी करा',
    copiedId: 'कॉपी केले',
    trackThisGrievance: 'ही तक्रार ट्रॅक करा',
    returnHome: 'होमवर परत जा',
    trackingHeading: 'तक्रार ट्रॅक करा',
    trackingSearchPlaceholder: 'तक्रार आयडी प्रविष्ट करा',
    trackingSearchBtn: 'शोधा',
    trackingNotFoundTitle: 'तक्रार सापडली नाही',
    trackingNotFoundDesc: 'कृपया तक्रार आयडी तपासा आणि पुन्हा प्रयत्न करा.',
    trackingTimelineHeading: 'स्थिती वेळापत्रक',
    trackingNoHistory: 'अद्याप कोणतीही स्थिती नोंद उपलब्ध नाही.',
    trackingDetailsToggle: 'अतिरिक्त तक्रार तपशील',
    trackingCommsHeading: 'अधिकृत अद्यतने',
    trackingNoComms: 'अद्याप कोणतेही अधिकृत अद्यतन प्रकाशित झालेले नाही.',
  },
}
