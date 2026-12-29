import { useReducedMotion } from 'motion/react'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { AuthTokenResponse } from '../../types/intake.ts'
import { LanguageSelector } from '../ui/index.ts'
import './landingTheme.css'

/* Set to true ONLY after checking that your backend really does it. false shows a "Planned" tag. */
const VERIFIED = {
  clarify: false,
  classify: true,
  duplicate: false,
  rag: false,
  sla: true,
  officerAssist: false,
  appeal: false,
  audit: false,
}

export interface PlatformStats {
  submitted: number
  resolved: number
  pending: number
  departments: number
}

interface LandingPageProps {
  onAuthenticated?: (session: AuthTokenResponse) => void
  onNavigateAuth?: (mode: 'login' | 'register') => void
  onSelectRole?: () => void
  /** Pass only real database values. Without this prop no numbers are shown. */
  stats?: PlatformStats
  contactEmail?: string
}

type L = [string, string, string] // English, Hindi, Marathi

const CATEGORIES = [
  { id: 'road', name: ['Road', 'सड़क', 'रस्ता'] as L, what: 'Potholes, broken road & footpath', dept: 'Public Works Department (PWD)', days: 7, keys: /pothole|road|footpath|सड़क|गड्ढ|रस्ता|खड्ड/giu },
  { id: 'water', name: ['Water', 'पानी', 'पाणी'] as L, what: 'Leakage, no supply & low pressure', dept: 'Water Supply Department', days: 3, keys: /water|leak|pipe|tap|पानी|नल|पाणी|गळती|नळ/giu },
  { id: 'electricity', name: ['Electricity', 'बिजली', 'वीज'] as L, what: 'Power cut, wire & transformer', dept: 'Electricity Department', days: 2, keys: /electric|power|wire|transformer|current|shock|बिजली|करंट|तार|वीज/giu },
  { id: 'streetlight', name: ['Streetlight', 'स्ट्रीट लाइट', 'पथदिवे'] as L, what: 'Non-working or flickering lights', dept: 'Electrical & Streetlight Wing', days: 4, keys: /street ?light|lamp|dark|स्ट्रीट ?लाइट|अंधेरा|पथदिव|अंधार/giu },
  { id: 'garbage', name: ['Garbage', 'कचरा', 'कचरा'] as L, what: 'Uncollected waste & overflowing bins', dept: 'Solid Waste Management', days: 2, keys: /garbage|waste|trash|dustbin|bin|smell|कचरा|कूड़ा|दुर्गंध/giu },
  { id: 'drainage', name: ['Drainage', 'नाली', 'गटार'] as L, what: 'Blocked drain & waterlogging', dept: 'Drainage & Sewerage Department', days: 3, keys: /drain|sewer|waterlog|flood|नाली|नाला|गटार|तुंब/giu },
]

const STEPS: { t: L; d: L }[] = [
  { t: ['Submit', 'दर्ज करें', 'नोंदवा'], d: ['Write or speak your complaint.', 'शिकायत लिखें या बोलें।', 'तक्रार लिहा किंवा बोला.'] },
  { t: ['AI analyses', 'AI विश्लेषण', 'AI विश्लेषण'], d: ['Suggests category and department.', 'श्रेणी और विभाग सुझाता है।', 'प्रकार आणि विभाग सुचवते.'] },
  { t: ['Department receives', 'विभाग को मिलती है', 'विभागाकडे जाते'], d: ['Reaches the responsible team.', 'ज़िम्मेदार टीम तक पहुँचती है।', 'जबाबदार पथकाकडे पोहोचते.'] },
  { t: ['Officer investigates', 'अधिकारी जाँच', 'अधिकारी तपास'], d: ['A person checks and acts.', 'अधिकारी जाँच कर कार्रवाई करता है।', 'अधिकारी तपासून कृती करतो.'] },
  { t: ['Resolution', 'समाधान', 'निराकरण'], d: ['You see the recorded outcome.', 'दर्ज परिणाम आप देखते हैं।', 'नोंदलेला निकाल तुम्ही पाहता.'] },
]

const AGENTS: { t: L; d: L; flag?: keyof typeof VERIFIED; human?: boolean }[] = [
  { t: ['Intake', 'इनटेक', 'इनटेक'], d: ['Asks for missing details.', 'अधूरी जानकारी पूछता है।', 'अपूर्ण माहिती विचारते.'], flag: 'clarify' },
  { t: ['Classification', 'वर्गीकरण', 'वर्गीकरण'], d: ['Identifies category, department and priority.', 'श्रेणी, विभाग और प्राथमिकता पहचानता है।', 'प्रकार, विभाग आणि प्राधान्य ओळखते.'], flag: 'classify' },
  { t: ['Duplicate detection', 'डुप्लिकेट पहचान', 'पुनरावृत्ती शोध'], d: ['Finds similar complaints.', 'मिलती-जुलती शिकायतें खोजता है।', 'सारख्या तक्रारी शोधते.'], flag: 'duplicate' },
  { t: ['Policy retrieval (RAG)', 'नीति खोज (RAG)', 'धोरण शोध (RAG)'], d: ['Brings relevant rules to the recommendation.', 'सुझाव के साथ संबंधित नियम लाता है।', 'संबंधित नियम आणते.'], flag: 'rag' },
  { t: ['SLA workflow', 'SLA निगरानी', 'SLA देखरेख'], d: ['Tracks due dates and supports escalation.', 'समय सीमा पर नज़र रखता है।', 'मुदतीवर लक्ष ठेवते.'], flag: 'sla' },
  { t: ['Resolution assistant', 'समाधान सहायक', 'निराकरण सहाय्यक'], d: ['Helps the officer investigate.', 'अधिकारी की जाँच में मदद करता है।', 'अधिकाऱ्याला मदत करते.'], flag: 'officerAssist' },
  { t: ['Human officer review', 'अधिकारी समीक्षा', 'अधिकारी पडताळणी'], d: ['AI never rejects a complaint or takes the final decision. An officer does.', 'AI शिकायत अस्वीकार या अंतिम निर्णय नहीं करता। अधिकारी करता है।', 'AI तक्रार नाकारत नाही किंवा अंतिम निर्णय घेत नाही.'], human: true },
]

const PORTALS: { t: L; d: L; flag?: keyof typeof VERIFIED }[] = [
  { t: ['Citizen portal', 'नागरिक पोर्टल', 'नागरिक पोर्टल'], d: ['Register, submit, track and view history.', 'पंजीकरण, शिकायत, ट्रैकिंग और इतिहास।', 'नोंदणी, तक्रार, ट्रॅकिंग आणि इतिहास.'] },
  { t: ['Officer workspace', 'अधिकारी कार्यक्षेत्र', 'अधिकारी कार्यक्षेत्र'], d: ['Review cases, investigate and resolve.', 'सौंपे मामलों की जाँच और समाधान।', 'प्रकरणे तपासा आणि निराकरण नोंदवा.'] },
  { t: ['Admin governance', 'प्रशासन', 'प्रशासन'], d: ['Manage officers, departments and oversight.', 'अधिकारी, विभाग और निगरानी।', 'अधिकारी, विभाग आणि देखरेख.'] },
  { t: ['Dispute and appeal', 'विवाद और अपील', 'हरकत आणि अपील'], d: ['Challenge an unresolved issue.', 'अधूरे समाधान को चुनौती दें।', 'अपूर्ण निराकरणाला हरकत घ्या.'], flag: 'appeal' },
  { t: ['Audit trail', 'ऑडिट रिकॉर्ड', 'ऑडिट नोंद'], d: ['Every action is recorded.', 'हर कार्रवाई दर्ज होती है।', 'प्रत्येक कृती नोंदवली जाते.'], flag: 'audit' },
]

const LIFE_STAGES: { label: L; tone: 'blue' | 'orange' | 'pink' | 'yellow' | 'green' }[] = [
  { label: ['Submitted', 'दर्ज', 'नोंदवली'], tone: 'blue' },
  { label: ['Under review', 'समीक्षा में', 'तपासणीत'], tone: 'orange' },
  { label: ['Assigned', 'सौंपी गई', 'सोपवली'], tone: 'pink' },
  { label: ['In progress', 'काम जारी', 'काम सुरू'], tone: 'yellow' },
  { label: ['Resolved', 'हल', 'निराकरण'], tone: 'green' },
]

const SNOWFLAKES = Array.from({ length: 28 }, (_, i) => ({
  id: i,
  left: `${(i * 3.7 + (i % 5) * 4) % 100}%`,
  size: 4 + (i % 4) * 2,
  duration: 11 + (i % 7) * 2.5,
  delay: -(i * 1.15),
  opacity: 0.45 + (i % 4) * 0.14,
}))

const FAQ: [L, L][] = [
  [['Who can file a complaint?', 'शिकायत कौन दर्ज कर सकता है?', 'तक्रार कोण नोंदवू शकतो?'], ['Anyone who creates a citizen account through the portal.', 'नागरिक खाता बनाने वाला कोई भी व्यक्ति।', 'नागरिक खाते तयार करणारी कोणीही व्यक्ती.']],
  [['Which languages can I use?', 'कौन-सी भाषाएँ?', 'कोणत्या भाषा?'], ['English, Hindi and Marathi.', 'अंग्रेज़ी, हिंदी और मराठी।', 'इंग्रजी, हिंदी आणि मराठी.']],
  [['Does AI decide my complaint?', 'क्या AI फ़ैसला करता है?', 'AI निर्णय घेते का?'], ['No. It suggests category, department, and priority; an authorised officer decides.', 'नहीं। AI सुझाव देता है, निर्णय अधिकारी लेता है।', 'नाही. AI सुचवते, अधिकारी निर्णय घेतो.']],
  [['How do I track my complaint status?', 'शिकायत की स्थिति कैसे देखें?', 'तक्रारीची स्थिती कशी पाहायची?'], ['Choose Citizen Portal, sign in, and open Track Grievance to view your ID, live due date, and timeline.', 'नागरिक पोर्टल चुनें, साइन इन करें और ट्रैक खोलें।', 'नागरिक पोर्टल निवडा, साइन इन करा आणि ट्रॅक उघडा.']],
  [['Can I add location automatically?', 'क्या लोकेशन अपने आप जुड़ सकती है?', 'ठिकाण आपोआप जोडता येते का?'], ['Yes. Use "Use my location" in Report an Issue or drag the map pin to the exact spot.', 'हाँ, "मेरा स्थान उपयोग करें" दबाएँ या मैप पिन खिसकाएँ।', 'होय, "माझे ठिकाण वापरा" दाबा किंवा नकाशावरील पिन हलवा.']],
  [['What if a complaint passes its due date?', 'समय सीमा निकल जाए तो क्या करें?', 'मुदत संपल्यास काय करावे?'], ['Inside Track Grievance you can view overdue days and generate a follow-up letter draft.', 'ट्रैक पेज पर देरी के दिन दिखते हैं और अनुस्मारक पत्र बन सकता है।', 'ट्रॅक पेजवर उशिराचे दिवस दिसतात आणि स्मरणपत्र तयार होते.']],
  [['Is my personal data safe?', 'क्या मेरी जानकारी सुरक्षित है?', 'माझी माहिती सुरक्षित आहे का?'], ['Official portals reject citizen accounts. Avoid uploading identity documents or card numbers.', 'अधिकारी पोर्टल नागरिक खातों को अस्वीकार करता है। दस्तावेज़ या कार्ड नंबर न लिखें।', 'अधिकारी पोर्टल नागरिक खाती नाकारते. ओळखपत्रे किंवा कार्ड नंबर लिहू नका.']],
  [['What if it is an emergency?', 'आपातकाल हो तो?', 'आणीबाणी असल्यास?'], ['Call 112 immediately. Do not wait for a portal complaint.', 'पहले 112 पर कॉल करें।', 'आधी 112 वर कॉल करा.']],
]

const T = {
  about: ['About', 'परिचय', 'माहिती'], how: ['How it works', 'कैसे काम करता है', 'कसे चालते'], ai: ['AI', 'AI', 'AI'], helpNav: ['FAQ & Help', 'मदद', 'मदत'],
  eyebrow: ['Smart governance for public service', 'जनसेवा के लिए स्मार्ट शासन', 'जनसेवेसाठी स्मार्ट प्रशासन'],
  h1: ['Your voice. Our responsibility.', 'आपकी आवाज़, हमारी ज़िम्मेदारी।', 'तुमचा आवाज, आमची जबाबदारी.'],
  sub: ['Intelligent Grievance Redressal System', 'इंटेलिजेंट शिकायत निवारण प्रणाली', 'इंटेलिजेंट तक्रार निवारण प्रणाली'],
  value: ['An AI-assisted, human-supervised platform that connects citizens, officers and administrators, so every public grievance can be followed to its resolution.', 'नागरिक, अधिकारी और प्रशासन को जोड़ने वाला AI-सहायता प्राप्त और मानव-निगरानी वाला मंच।', 'नागरिक, अधिकारी आणि प्रशासन यांना जोडणारे AI-सहाय्यित, मानवी देखरेखीखालील व्यासपीठ.'],
  register: ['Register / Sign in via Portal', 'पोर्टल से दर्ज या साइन इन करें', 'पोर्टलवरून नोंदणी / साइन इन'],
  track: ['Already registered? Track your grievance', 'पहले से पंजीकृत? शिकायत ट्रैक करें', 'आधीच नोंदणी? तक्रार ट्रॅक करा'],
  portal: ['Choose portal: Citizen or Official', 'पोर्टल चुनें: नागरिक या अधिकारी', 'पोर्टल निवडा: नागरिक किंवा अधिकारी'],
  covers: ['What the platform covers', 'मंच क्या संभालता है', 'व्यासपीठ काय हाताळते'],
  liveT: ['Live platform statistics', 'लाइव आँकड़े', 'थेट आकडेवारी'],
  cats: ['complaint categories', 'शिकायत श्रेणियाँ', 'तक्रार प्रकार'], depts: ['departments', 'विभाग', 'विभाग'], langs: ['languages', 'भाषाएँ', 'भाषा'], roles: ['user roles', 'उपयोगकर्ता भूमिकाएँ', 'वापरकर्ता भूमिका'],
  submitted: ['submitted', 'दर्ज', 'नोंदवलेल्या'], resolved: ['resolved', 'हल', 'निराकरण'], pending: ['pending', 'लंबित', 'प्रलंबित'],
  life: ['Where your complaint can be', 'शिकायत की अवस्थाएँ', 'तक्रारीचे टप्पे'],
  openT: ['You can follow it', 'आप नज़र रख सकते हैं', 'तुम्ही लक्ष ठेवू शकता'],
  open: ['Every complaint gets an ID. Sign in to see its status, due date and official updates.', 'हर शिकायत को ID मिलती है। स्थिति, समय सीमा और आधिकारिक अपडेट देखें।', 'प्रत्येक तक्रारीला ID मिळते. स्थिती, मुदत आणि अधिकृत माहिती पाहा.'],
  acctT: ['People stay accountable', 'जवाबदेही इंसानों की', 'जबाबदारी माणसांची'],
  acct: ['AI helps with analysis and recommendations. Authorised officers remain responsible for decisions and resolutions.', 'AI विश्लेषण और सुझाव में मदद करता है। निर्णय की ज़िम्मेदारी अधिकारियों की है।', 'AI विश्लेषणात मदत करते. निर्णयाची जबाबदारी अधिकाऱ्यांची आहे.'],
  intel: ['Intelligence behind every grievance', 'हर शिकायत के पीछे बुद्धिमत्ता', 'प्रत्येक तक्रारीमागील बुद्धिमत्ता'],
  intelSub: ['Move your cursor across the water surface. Agents work in a chain, and a human has the last word.', 'कर्सर घुमाकर देखें। एजेंट क्रम से काम करते हैं, अंतिम निर्णय इंसान का।', 'कर्सर फिरवून पाहा. एजंट क्रमाने काम करतात, अंतिम निर्णय माणसाचा.'],
  planned: ['Planned', 'प्रस्तावित', 'नियोजित'],
  caps: ['One platform, three roles', 'एक मंच, तीन भूमिकाएँ', 'एक व्यासपीठ, तीन भूमिका'],
  dir: ['Departments and categories', 'विभाग और श्रेणियाँ', 'विभाग आणि प्रकार'],
  target: ['Target days', 'लक्ष्य दिन', 'लक्ष्य दिवस'], cat: ['Category', 'श्रेणी', 'प्रकार'], dept: ['Department', 'विभाग', 'विभाग'],
  demo: ['Try a sample complaint', 'नमूना शिकायत आज़माएँ', 'नमुना तक्रार वापरून पाहा'],
  demoNote: ['No account needed. This preview matches keywords in your text; it is not the AI model. Full AI analysis runs after you sign in.', 'खाता ज़रूरी नहीं। यह पूर्वावलोकन आपके शब्द मिलाता है, AI मॉडल नहीं है। पूरा विश्लेषण साइन इन के बाद।', 'खाते नको. हे पूर्वावलोकन तुमचे शब्द जुळवते, AI मॉडेल नाही.'],
  demoPh: ['Example: Water pipe is leaking near the school since Monday', 'उदाहरण: स्कूल के पास सोमवार से पानी का पाइप लीक है', 'उदा. शाळेजवळ सोमवारपासून पाण्याची पाइप गळते आहे'],
  preview: ['Preview result', 'पूर्वावलोकन', 'पूर्वावलोकन'],
  evidence: ['Words from your complaint behind this match', 'आपके शब्द जिनसे यह मिलान हुआ', 'या जुळणीमागील तुमचे शब्द'],
  missing: ['Still missing', 'अभी बाकी', 'अजून हवे'], where: ['Location', 'स्थान', 'ठिकाण'], when: ['Since when', 'कब से', 'केव्हापासून'],
  noMatch: ['No category matched. You can choose one yourself while registering.', 'कोई श्रेणी नहीं मिली। दर्ज करते समय खुद चुनें।', 'प्रकार जुळला नाही. नोंदवताना स्वतः निवडा.'],
  danger: ['This may be dangerous. Call 112 now.', 'यह ख़तरनाक हो सकता है। अभी 112 पर कॉल करें।', 'हे धोकादायक असू शकते. आता 112 वर कॉल करा.'],
  copy: ['Copy text & choose portal', 'टेक्स्ट कॉपी करें और पोर्टल चुनें', 'मजकूर कॉपी करा आणि पोर्टल निवडा'],
  journey: ['Follow one example from start to finish', 'एक उदाहरण शुरू से अंत तक', 'एक उदाहरण सुरुवातीपासून शेवटपर्यंत'],
  example: ['Illustrative example, not a real case', 'उदाहरण मात्र, असली मामला नहीं', 'फक्त उदाहरण, खरे प्रकरण नाही'],
  next: ['Next', 'आगे', 'पुढे'], restart: ['Start again', 'फिर से', 'पुन्हा'],
  secT: ['Security and privacy', 'सुरक्षा और निजता', 'सुरक्षा आणि गोपनीयता'],
  sec: ['Complaints need a signed-in account. The Official Portal refuses citizen accounts. Do not add identity documents or card numbers to a complaint. The home page preview runs in your browser and sends nothing.', 'शिकायत के लिए साइन इन ज़रूरी है। अधिकारी पोर्टल नागरिक खाते स्वीकार नहीं करता। पहचान दस्तावेज़ या कार्ड नंबर न लिखें। पूर्वावलोकन आपके ब्राउज़र में ही चलता है।', 'तक्रारीसाठी साइन इन आवश्यक. अधिकारी पोर्टल नागरिक खाती नाकारते. ओळखपत्रे किंवा कार्ड क्रमांक लिहू नका.'],
  faq: ['Frequently Asked Questions & Help', 'सामान्य प्रश्न और सहायता', 'नेहमीचे प्रश्न आणि मदत'],
  faqSub: ['Everything you need to know before filing or tracking a civic grievance.', 'शिकायत दर्ज करने या ट्रैक करने से पहले ज़रूरी जानकारी।', 'तक्रार नोंदवण्यापूर्वी किंवा ट्रॅक करण्यापूर्वी आवश्यक माहिती.'],
  privacy: ['Privacy', 'निजता', 'गोपनीयता'], terms: ['Terms', 'शर्तें', 'अटी'], access: ['Accessibility', 'सुलभता', 'सुलभता'], help: ['Help', 'मदद', 'मदत'],
  privacyText: ['We use your account details and complaint text to route and track your grievance. This is a hackathon prototype.', 'आपका खाता विवरण और शिकायत का उपयोग उसे भेजने और ट्रैक करने के लिए होता है। यह हैकाथॉन प्रोटोटाइप है।', 'तुमची माहिती तक्रार पाठवण्यासाठी आणि ट्रॅक करण्यासाठी वापरली जाते. हे हॅकॅथॉन प्रोटोटाइप आहे.'],
  termsText: ['File true complaints only. This prototype is not an official government service.', 'केवल सच्ची शिकायत दर्ज करें। यह आधिकारिक सरकारी सेवा नहीं है।', 'खरी तक्रारच नोंदवा. ही अधिकृत सरकारी सेवा नाही.'],
  accessText: ['Keyboard navigation, visible focus, three languages, larger-text friendly layout and reduced motion support.', 'कीबोर्ड नेविगेशन, स्पष्ट फ़ोकस, तीन भाषाएँ और कम गति विकल्प।', 'कीबोर्ड वापर, स्पष्ट फोकस, तीन भाषा आणि कमी हालचाल.'],
  helpText: ['Emergency: call 112. For a filed complaint, open the portal, sign in, and go to Track Grievance.', 'आपातकाल: 112 पर कॉल करें। दर्ज शिकायत के लिए पोर्टल खोलें और ट्रैक देखें।', 'आणीबाणी: 112 वर कॉल करा.'],
} satisfies Record<string, L>

export function LandingPage({ onSelectRole, stats, contactEmail }: LandingPageProps) {
  const { t, i18n } = useTranslation(['common', 'auth'])
  const reduced = Boolean(useReducedMotion())
  const code = (i18n?.language ?? 'en').slice(0, 2)
  const li = code === 'hi' ? 1 : code === 'mr' ? 2 : 0
  const s = (x: L) => x[li]

  const [heroView, setHeroView] = useState<'reported' | 'resolved'>('reported')
  const [text, setText] = useState('')
  const [sample, setSample] = useState('')
  const [step, setStep] = useState(0)
  const [info, setInfo] = useState<'privacy' | 'terms' | 'access' | 'help' | null>(null)
  const [liquidPos, setLiquidPos] = useState({ x: 50, y: 50 })
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    if (info) dialog.current?.showModal?.()
  }, [info])

  const go = (id: string) => document.getElementById(id)?.scrollIntoView?.({ behavior: reduced ? 'auto' : 'smooth' })
  const selectRole = () => (onSelectRole ? onSelectRole() : window.location.assign('/select-role'))

  const scored = CATEGORIES.map((c) => ({ c, hits: [...new Set(sample.match(c.keys) ?? [])] })).sort((a, b) => b.hits.length - a.hits.length)
  const match = scored[0]?.hits.length ? scored[0] : null
  const danger = /live wire|shock|fire|gas leak|collapse|करंट|आग/i.test(sample)
  const missing = [
    !/near|opposite|behind|road|lane|colony|nagar|chowk|के पास|जवळ|मार्ग|नगर|चौक/i.test(sample) && T.where,
    !/since|today|yesterday|week|month|day|से|कल|आज|पासून|काल/i.test(sample) && T.when,
  ].filter(Boolean) as L[]

  const journey: [L, L][] = [
    [['Citizen', 'नागरिक', 'नागरिक'], ['"The street light outside our lane has been off for a week."', '"हमारी गली की स्ट्रीट लाइट एक हफ़्ते से बंद है।"', '"आमच्या गल्लीतील पथदिवा आठवडाभर बंद आहे."']],
    [['AI suggestion', 'AI सुझाव', 'AI सूचना'], ['Category: Streetlight. Department: Electrical & Streetlight Wing.', 'श्रेणी: स्ट्रीट लाइट। विभाग: विद्युत शाखा।', 'प्रकार: पथदिवे. विभाग: विद्युत शाखा.']],
    [['Officer', 'अधिकारी', 'अधिकारी'], ['Reviews the suggestion, checks the site and records the action.', 'सुझाव जाँचता है, मौका देखता है और कार्रवाई दर्ज करता है।', 'सूचना तपासतो, जागा पाहतो आणि कृती नोंदवतो.']],
    [['Citizen tracking', 'नागरिक ट्रैकिंग', 'नागरिक ट्रॅकिंग'], ['Sees the new status and the official message.', 'नई स्थिति और आधिकारिक संदेश देखता है।', 'नवीन स्थिती आणि अधिकृत संदेश पाहतो.']],
  ]

  const tag = (flag?: keyof typeof VERIFIED) => flag && !VERIFIED[flag] && <span className="lp-tag">{s(T.planned)}</span>
  const numbers: [number, L][] = stats
    ? [[stats.submitted, T.submitted], [stats.resolved, T.resolved], [stats.pending, T.pending], [stats.departments, T.depts]]
    : [[CATEGORIES.length, T.cats], [CATEGORIES.length, T.depts], [3, T.langs], [3, T.roles]]

  function handleLiquidMove(e: React.MouseEvent<HTMLElement>) {
    const rect = e.currentTarget.getBoundingClientRect()
    setLiquidPos({
      x: ((e.clientX - rect.left) / rect.width) * 100,
      y: ((e.clientY - rect.top) / rect.height) * 100,
    })
  }

  return (
    <div className="lp" id="top">
      {/* Persistent slow white snowfall */}
      {!reduced && (
        <div className="lp-snow" aria-hidden="true">
          {SNOWFLAKES.map((f) => (
            <span
              key={f.id}
              className="lp-flake"
              style={{
                left: f.left,
                width: `${f.size}px`,
                height: `${f.size}px`,
                animationDuration: `${f.duration}s`,
                animationDelay: `${f.delay}s`,
                opacity: f.opacity,
              }}
            />
          ))}
        </div>
      )}

      <header className="lp-nav">
        <a href="#top" className="lp-brand" onClick={(e) => { e.preventDefault(); go('top') }}>
          <svg viewBox="0 0 36 20" width="30" height="17" fill="currentColor" aria-hidden="true"><path d="M2 18L10 2l6 10 6-10 8 16h-6l-2-5-6 5-6-5-2 5H2z" /></svg>
          HackFusion 4.0
        </a>
        <nav aria-label="Primary navigation">
          <button type="button" onClick={() => go('about')}>{s(T.about)}</button>
          <button type="button" onClick={() => go('how')}>{s(T.how)}</button>
          <button type="button" onClick={() => go('ai')}>{s(T.ai)}</button>
          <button type="button" onClick={() => go('faq-help')}>{s(T.helpNav)}</button>
          <button type="button" onClick={selectRole}>{t('common:login')}</button>
          <LanguageSelector variant="select" />
        </nav>
      </header>

      <main>
        {/* Option 1: Problem -> Resolution Interactive Split-Reveal Hero */}
        <section className="lp-hero" aria-labelledby="hero-heading">
          <div className="lp-hero-left">
            <span className="lp-eyebrow-pill">{s(T.eyebrow)}</span>
            <h1 id="hero-heading">{s(T.h1)}</h1>
            <h2>{s(T.sub)}</h2>
            <p>{s(T.value)}</p>
            <div className="lp-hero-actions">
              <button type="button" className="lp-primary" onClick={selectRole}>{s(T.register)}</button>
              <button type="button" className="lp-btn-soft" onClick={selectRole}>{s(T.track)}</button>
            </div>
          </div>

          <div className="lp-hero-right">
            <div className="lp-reveal-card">
              <div className="lp-reveal-toggle" role="tablist" aria-label="Complaint transformation preview">
                <button
                  type="button"
                  role="tab"
                  aria-selected={heroView === 'reported'}
                  onClick={() => setHeroView('reported')}
                >
                  Reported
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={heroView === 'resolved'}
                  onClick={() => setHeroView('resolved')}
                >
                  Resolved
                </button>
              </div>

              {heroView === 'reported' ? (
                <div className="lp-reveal-body is-reported">
                  <div className="lp-reveal-meta">
                    <span className="lp-chip lp-chip-blue">Submitted</span>
                    <span className="lp-chip lp-chip-orange">High Priority</span>
                  </div>
                  <h3>Large potholes near school gate</h3>
                  <p>Citizen reported deep waterlogged potholes causing daily traffic risk. Location pinned on map with photo evidence.</p>
                  <div className="lp-reveal-foot">
                    <span>PWD · Roads Wing</span>
                    <span>Target: 7 days</span>
                  </div>
                </div>
              ) : (
                <div className="lp-reveal-body is-resolved">
                  <div className="lp-reveal-meta">
                    <span className="lp-chip lp-chip-green">Resolved ✓</span>
                    <span className="lp-chip lp-chip-yellow">Officer Verified</span>
                  </div>
                  <h3>Road patched &amp; cleared in 3 days</h3>
                  <p>Department team inspected the site, filled the potholes, and logged the resolution summary with timeline audit record.</p>
                  <div className="lp-reveal-foot">
                    <span>Status: Verified</span>
                    <span>SLA Met · 4 days early</span>
                  </div>
                </div>
              )}
            </div>
          </div>
        </section>

        <section id="about">
          <h2>{s(stats ? T.liveT : T.covers)}</h2>
          <dl className="lp-numbers">
            {numbers.map(([n, label]) => (
              <div key={label[0]}><dd>{n.toLocaleString(`${['en', 'hi', 'mr'][li]}-IN`)}</dd><dt>{s(label)}</dt></div>
            ))}
          </dl>
        </section>

        {/* Interconnected steps: clearly greyed out until the moving lime line passes through */}
        <section id="how">
          <h2>{s(T.how)}</h2>
          <div className="lp-steps-wrap">
            <div className="lp-steps-line" aria-hidden="true">
              <div className="lp-steps-pulse" />
            </div>
            <ol className="lp-steps">
              {STEPS.map((x, idx) => (
                <li key={x.t[0]} style={{ '--step-i': idx } as React.CSSProperties}>
                  <span className="lp-step-dot" aria-hidden="true" />
                  <strong>{s(x.t)}</strong>
                  <span>{s(x.d)}</span>
                </li>
              ))}
            </ol>
          </div>

          {/* Colourful pills including blue Submitted */}
          <h3>{s(T.life)}</h3>
          <ol className="lp-life">
            {LIFE_STAGES.map((x) => (
              <li key={x.label[0]} data-tone={x.tone}>{s(x.label)}</li>
            ))}
          </ol>

          <div className="lp-two">
            <article><h3>{s(T.openT)}</h3><p>{s(T.open)}</p></article>
            <article className="lp-cream-card"><h3>{s(T.acctT)}</h3><p>{s(T.acct)}</p></article>
          </div>
        </section>

        {/* AI Section: White/Silver box with cursor-reactive liquid water effect */}
        <section
          id="ai"
          className="lp-liquid-box"
          onMouseMove={handleLiquidMove}
          style={{ '--lx': `${liquidPos.x}%`, '--ly': `${liquidPos.y}%` } as React.CSSProperties}
        >
          <div className="lp-liquid-layer" aria-hidden="true" />
          <div className="lp-liquid-content">
            <h2>{s(T.intel)}</h2>
            <p>{s(T.intelSub)}</p>
            <ol className="lp-agents">
              {AGENTS.map((a) => (
                <li key={a.t[0]} data-human={a.human}>
                  <strong>{s(a.t)}</strong> {tag(a.flag)}
                  <span>{s(a.d)}</span>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* One Platform, Three Roles: Single horizontal line, no outer wrapper box, fat animated rainbow edge */}
        <section>
          <h2>{s(T.caps)}</h2>
          <div className="lp-roles-row">
            {PORTALS.map((p) => (
              <article key={p.t[0]} className="lp-role-card">
                <h3>{s(p.t)} {tag(p.flag)}</h3>
                <p>{s(p.d)}</p>
              </article>
            ))}
          </div>

          <h3>{s(T.dir)}</h3>
          <div className="lp-scroll">
            <table>
              <thead><tr><th>{s(T.cat)}</th><th>{s(T.dept)}</th><th>{s(T.target)}</th></tr></thead>
              <tbody>
                {CATEGORIES.map((c) => (
                  <tr key={c.id}><td><strong>{s(c.name)}</strong><small>{c.what}</small></td><td>{c.dept}</td><td>{c.days}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section id="demo">
          <h2>{s(T.demo)}</h2>
          <p>{s(T.demoNote)}</p>
          <div className="lp-two">
            <form onSubmit={(e) => { e.preventDefault(); setSample(text.trim()) }}>
              <textarea rows={5} maxLength={500} value={text} placeholder={s(T.demoPh)} aria-label={s(T.demo)} onChange={(e) => setText(e.target.value)} />
              <button type="submit" className="lp-primary" disabled={text.trim().length < 10}>{s(T.preview)}</button>
            </form>
            <article aria-live="polite">
              {!sample && <p>{s(T.demoPh)}</p>}
              {sample && (
                <>
                  {danger && <p className="lp-danger" role="alert">{s(T.danger)}</p>}
                  {match ? (
                    <>
                      <h3>{s(match.c.name)}: {match.c.dept}</h3>
                      <p>{s(T.evidence)}: {match.hits.map((h) => (<mark key={h}>{h}</mark>))}</p>
                    </>
                  ) : (<p>{s(T.noMatch)}</p>)}
                  {missing.length > 0 && <p>{s(T.missing)}: {missing.map(s).join(', ')}</p>}
                  <button type="button" className="lp-primary" onClick={() => { void navigator.clipboard?.writeText(sample).catch(() => {}); selectRole() }}>{s(T.copy)}</button>
                </>
              )}
            </article>
          </div>

          <h3>{s(T.journey)}</h3>
          <article>
            <div className="lp-tabs">
              {journey.map(([who], i) => (<button key={who[0]} type="button" aria-pressed={step === i} onClick={() => setStep(i)}>{s(who)}</button>))}
            </div>
            <p className="lp-quote" aria-live="polite">{s(journey[step][1])}</p>
            <small>{s(T.example)}</small>
            <button type="button" className="lp-link" onClick={() => setStep((step + 1) % journey.length)}>{s(step === journey.length - 1 ? T.restart : T.next)}</button>
          </article>
        </section>

        {/* Replaced embedded AuthPanel with Expanded FAQ & Help */}
        <section id="faq-help">
          <div className="lp-faq-head">
            <div>
              <h2>{s(T.faq)}</h2>
              <p>{s(T.faqSub)}</p>
            </div>
            <button type="button" className="lp-primary" onClick={selectRole}>{s(T.portal)}</button>
          </div>
          <div className="lp-two">
            <div>
              {FAQ.slice(0, 4).map(([q, a]) => (<details key={q[0]}><summary>{s(q)}</summary><p>{s(a)}</p></details>))}
            </div>
            <div>
              {FAQ.slice(4).map(([q, a]) => (<details key={q[0]}><summary>{s(q)}</summary><p>{s(a)}</p></details>))}
            </div>
          </div>
          <article className="lp-cream-card" style={{ marginTop: '1.25rem' }}>
            <h3>{s(T.secT)}</h3>
            <p style={{ marginBottom: 0 }}>{s(T.sec)}</p>
          </article>
        </section>
      </main>

      <footer className="lp-footer">
        <strong>HackFusion 4.0</strong>
        {(['help', 'privacy', 'terms', 'access'] as const).map((k) => (<button key={k} type="button" onClick={() => setInfo(k)}>{s(T[k])}</button>))}
        {contactEmail && <a href={`mailto:${contactEmail}`}>{contactEmail}</a>}
      </footer>

      {info && (
        <dialog ref={dialog} className="lp-dialog" onClose={() => setInfo(null)} aria-label={s(T[info])}>
          <h2>{s(T[info])}</h2>
          <p>{s(T[`${info}Text`])}</p>
          <button type="button" className="lp-primary" onClick={() => setInfo(null)}>OK</button>
        </dialog>
      )}
    </div>
  )
}