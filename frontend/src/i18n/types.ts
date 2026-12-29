export type SupportedLocale = 'en' | 'hi' | 'mr' | 'hi-Latn' | 'gu' | 'ur'

export interface LocaleMeta {
  code: SupportedLocale
  shortLabel: string
  nativeLabel: string
  englishName: string
  dir: 'ltr' | 'rtl'
  intlLocale: string
}

export const SUPPORTED_LOCALES: readonly LocaleMeta[] = [
  {
    code: 'en',
    shortLabel: 'EN',
    nativeLabel: 'English',
    englishName: 'English',
    dir: 'ltr',
    intlLocale: 'en-IN',
  },
  {
    code: 'hi',
    shortLabel: 'हिन्दी',
    nativeLabel: 'हिन्दी',
    englishName: 'Hindi',
    dir: 'ltr',
    intlLocale: 'hi-IN',
  },
  {
    code: 'mr',
    shortLabel: 'मराठी',
    nativeLabel: 'मराठी',
    englishName: 'Marathi',
    dir: 'ltr',
    intlLocale: 'mr-IN',
  },
  {
    code: 'hi-Latn',
    shortLabel: 'Hinglish',
    nativeLabel: 'Hinglish',
    englishName: 'Hinglish',
    dir: 'ltr',
    intlLocale: 'hi-IN',
  },
  {
    code: 'gu',
    shortLabel: 'ગુજરાતી',
    nativeLabel: 'ગુજરાતી',
    englishName: 'Gujarati',
    dir: 'ltr',
    intlLocale: 'gu-IN',
  },
  {
    code: 'ur',
    shortLabel: 'اردو',
    nativeLabel: 'اردو',
    englishName: 'Urdu',
    dir: 'rtl',
    intlLocale: 'ur-IN',
  },
] as const

export interface TranslationBundle {
  common: {
    appName: string
    languageLabel: string
    home: string
    howItWorks: string
    trackGrievance: string
    login: string
    signIn: string
    signOut: string
    refresh: string
    close: string
    cancel: string
    confirm: string
    retry: string
    loading: string
    menu: string
    closeMenu: string
    copyId: string
    copied: string
    showValue: string
    hideValue: string
    demoEnv: string
    notAvailable: string
    unsupportedRoleTitle: string
    unsupportedRoleDesc: string
  }
  auth: {
    sectionTitle: string
    sectionLead: string
    signInTitle: string
    registerTitle: string
    signInTab: string
    registerTab: string
    subtitle: string
    emailLabel: string
    fullNameLabel: string
    passwordLabel: string
    passwordPlaceholder: string
    authenticating: string
    createAccountBtn: string
    accountCreatedNotice: string
    trackRedirectNotice: string
    networkError: string
  }
  citizen: {
    portalTitle: string
    navHome: string
    navRegister: string
    navTrack: string
    navConversational: string
    heroEyebrow: string
    heroTitle: string
    heroCopy: string
    heroPrimaryCta: string
    heroSecondaryCta: string
    howItWorksTitle: string
    howItWorksLead: string
    step1Title: string
    step1Desc: string
    step2Title: string
    step2Desc: string
    step3Title: string
    step3Desc: string
    homeHeading: string
    homeSubtitle: string
    quickRegister: string
    quickTrack: string
    recentHeading: string
    noGrievancesTitle: string
    noGrievancesDesc: string
    loadErrorTitle: string
    viewTimeline: string
    signedInAs: string
  }
  grievance: {
    wizardTitle: string
    step1: string
    step2: string
    step3: string
    step4: string
    selectCategoryLabel: string
    shortTitleLabel: string
    complaintDetailsLabel: string
    talukaLabel: string
    localityLabel: string
    voiceEvidenceHeading: string
    voiceEvidenceDesc: string
    reviewHeading: string
    confirmTruthCheckbox: string
    nextStep: string
    previousStep: string
    confirmSubmitBtn: string
    submittingBtn: string
    submittedHeading: string
    submittedDesc: string
    grievanceIdLabel: string
    departmentLabel: string
    statusLabel: string
    priorityLabel: string
    createdAtLabel: string
    backToHome: string
    trackThisGrievance: string
    conversationalTitle: string
    reviewEditHeading: string
    conversationTurns: string
    submittedReceiptHeading: string
  }
  tracking: {
    heading: string
    subtitle: string
    grievanceIdLabel: string
    grievanceIdPlaceholder: string
    trackButton: string
    trackBannerPrompt: string
    notFoundTitle: string
    notFoundDesc: string
    timelineHeading: string
    resolutionHeading: string
    disputeHeading: string
    disputeReasonLabel: string
    submitDisputeBtn: string
    confirmSolvedBtn: string
    reopenBtn: string
    statusSubmitted: string
    statusAssigned: string
    statusInProgress: string
    statusDisputed: string
    statusResolved: string
    statusClosed: string
    statusRejected: string
    statusReopened: string
  }
  officer: {
    workspaceTitle: string
    adminTitle: string
    signedInMeta: string
    summarySlaAlerts: string
    summaryBreached: string
    summaryDisputed: string
    summaryQueue: string
    tabSlaAlerts: string
    tabQueue: string
    tabDisputed: string
    tabEval: string
    slaHeading: string
    slaSubheading: string
    queueHeading: string
    queueSubheading: string
    searchQueueLabel: string
    searchQueuePlaceholder: string
    statusFilterLabel: string
    allStatuses: string
    openDetails: string
    reviewAi: string
    communicate: string
    workflow: string
    automation: string
    detailHeading: string
    confirmedRecordHeading: string
    categoryLabel: string
    departmentLabel: string
    priorityLabel: string
    latestResolutionLabel: string
    historyHeading: string
    noHistory: string
    workflowOversightHeading: string
    workflowOversightLine: string
    updateStatusHeading: string
    targetStatusLabel: string
    resolutionSummaryLabel: string
    citizenSummaryLabel: string
    internalNoteLabel: string
    submitStatusBtn: string
    assignHeading: string
    officerUserIdLabel: string
    departmentIdLabel: string
    assignmentReasonLabel: string
    assignBtn: string
    returnToDetails: string
    queueErrorTitle: string
    emptyQueueTitle: string
    emptyQueueDesc: string
    clearFilters: string
  }
  ai: {
    tabAiInvestigation: string
    tabWorkflow: string
    tabCommunication: string
    tabAutomation: string
    advisoryAiTitle: string
    advisoryAiBody: string
    workflowBannerTitle: string
    workflowBannerBody: string
    commBannerTitle: string
    commBannerBody: string
    autoBannerTitle: string
    autoBannerBody: string
    aiToolsHeading: string
    openAiInvestigation: string
    recHeading: string
    noRecsHeading: string
    groundedRecHeading: string
    verifiedFactsHeading: string
    claimsHeading: string
    assumptionsHeading: string
    evidenceGapsHeading: string
    retrievedEvidenceHeading: string
    officerDecisionHeading: string
    wfStageProgression: string
    wfSuggestionsVsEvidence: string
    wfExecutionHistory: string
    commHeading: string
    noCommsHeading: string
    commConfirmDecision: string
    autoHeading: string
    autoTaskQueue: string
    autoProposals: string
    autoHistory: string
    evalHeading: string
    evalPerCase: string
    evalRunHistory: string
    evalStageTelemetry: string
  }
  admin: {
    disputedHeading: string
    reopenBtn: string
    closeBtn: string
    rejectBtn: string
    confirmAssignmentTitle: string
    confirmStatusTitle: string
  }
  validation: {
    grievanceIdMin: string
    selectCategory: string
    titleMin: string
    detailsMin: string
    resolutionSummaryMin: string
    citizenSummaryMin: string
    internalNoteMin: string
    officerIdRequired: string
    assignReasonMin: string
  }
  notifications: {
    statusUpdatedTitle: string
    statusUpdatedDesc: string
    statusUpdateFailed: string
    grievanceAssignedTitle: string
    grievanceAssignedDesc: string
    assignmentFailed: string
    genericNetworkError: string
  }
}
