/* ProofMark Studio — tool catalog with color tokens + big SVG illustrations */

const CATEGORIES = [
  { id:'all',       label:'All tools',       tone:'#7cb0ff' },
  { id:'organize',  label:'Organize',        tone:'#ffb366' },
  { id:'convert',   label:'Convert',         tone:'#a57cff' },
  { id:'edit',      label:'View & Edit',     tone:'#5ee59b' },
  { id:'sign',      label:'Sign & Secure',   tone:'#ff6b8a' },
  { id:'proof',     label:'Proofing',        tone:'#7cb0ff' },
  { id:'ai',        label:'AI PDF',          tone:'#62e0d9' },
  { id:'workflow',  label:'Workflow',        tone:'#f0c674' },
];

// Grouping with colors, for the SmallPDF-style section layout
const GROUPS = [
  { id:'organize', label:'Organize PDF',        tone:'#ff7a45', pastel:'#3a1f10', desc:'Reshape documents: merge, split, reorder, compress.' },
  { id:'convert-from', label:'Convert from PDF', tone:'#a57cff', pastel:'#1f1533', desc:'Turn PDFs into Word, Excel, images, text, HTML.' },
  { id:'convert-to',   label:'Convert to PDF',   tone:'#7cb0ff', pastel:'#0f2036', desc:'Create PDFs from Word, images, HTML, markdown, OCR.' },
  { id:'edit',     label:'View & Edit',         tone:'#5ee59b', pastel:'#0f2a1c', desc:'Annotate, number, crop, redact, watermark.' },
  { id:'sign',     label:'Sign & Secure',       tone:'#ff6b8a', pastel:'#2e1018', desc:'Sign, protect, unlock, flatten documents.' },
  { id:'proof',    label:'Proofing',            tone:'#62e0d9', pastel:'#0b2a2a', desc:'Hidden characters, whitespace, typography, reports.' },
  { id:'ai',       label:'AI PDF',              tone:'#f0c674', pastel:'#2a2210', desc:'Assistants, chat, summaries, translation.' },
  { id:'workflow', label:'Workflow',            tone:'#8a96b8', pastel:'#161a24', desc:'Intake, review, delivery, standards, publishing.' },
];

// Catalog-wide honest defaults surfaced in the tool drawer.
// Per-tool overrides (`maxFileSizeMB`, `updatedAt`) take precedence when set.
// 512 MB matches the real upload cap; bumped together with the upstream PDF service.
const HUB_MAX_FILE_SIZE_MB = 512;
const CATALOG_UPDATED_AT = '2026-04-23';

// `icon` renders the tile illustration; `output` is the result type shown in the drawer.
const TOOLS = [
  // ORGANIZE
  { slug:'merge-pdf',         title:'Merge PDF',       group:'organize',     cat:'organize', status:'live',    pin:true,  icon:'merge',    output:'PDF',    desc:'Combine multiple PDFs into a single document.', popular:true },
  { slug:'split-pdf',         title:'Split PDF',       group:'organize',     cat:'organize', status:'live',    pin:true,  icon:'split',    output:'PDF',    desc:'Split by range, fixed chunks, or every N pages.', popular:true },
  { slug:'extract-pdf-pages', title:'Extract Pages',   group:'organize',     cat:'organize', status:'beta',               icon:'extract',  output:'PDF',    desc:'Pull selected pages into a new file.' },
  { slug:'organize-pdf',      title:'Organize PDF',    group:'organize',     cat:'organize', status:'live',               icon:'grid',     output:'PDF',    desc:'Resequence and reorganize page structure visually.' },
  { slug:'compress-pdf',      title:'Compress PDF',    group:'organize',     cat:'organize', status:'live',               icon:'compress', output:'PDF',    desc:'Shrink file size without losing structure.', popular:true },
  { slug:'rotate-pdf',        title:'Rotate PDF',      group:'organize',     cat:'organize', status:'live',               icon:'rotate',   output:'PDF',    desc:'Rotate pages and normalize orientation.' },
  { slug:'delete-pdf-pages',  title:'Delete Pages',    group:'organize',     cat:'organize', status:'live',               icon:'minus',    output:'PDF',    desc:'Remove unwanted pages before delivery.' },

  // CONVERT FROM PDF
  { slug:'pdf-to-word',     title:'PDF → Word',     group:'convert-from', cat:'convert',  status:'planned', icon:'docx', output:'Word',     desc:'Editable .docx output.', popular:true },
  { slug:'pdf-to-excel',    title:'PDF → Excel',    group:'convert-from', cat:'convert',  status:'planned', icon:'xlsx', output:'Excel',    desc:'Tables and data to spreadsheets.' },
  { slug:'pdf-to-ppt',      title:'PDF → PPT',      group:'convert-from', cat:'convert',  status:'planned', icon:'pptx', output:'PowerPoint', desc:'Slide-ready PowerPoint output.' },
  { slug:'pdf-to-jpg',      title:'PDF → JPG',      group:'convert-from', cat:'convert',  status:'live',    icon:'jpg',  output:'JPG',      desc:'Export pages as JPG images.', popular:true },
  { slug:'pdf-to-png',      title:'PDF → PNG',      group:'convert-from', cat:'convert',  status:'live',    icon:'png',  output:'PNG',      desc:'Export pages as PNG images.' },
  { slug:'pdf-to-text',     title:'PDF → Text',     group:'convert-from', cat:'convert',  status:'live',    icon:'txt',  output:'Text',     desc:'Extract clean text.' },
  { slug:'pdf-to-markdown', title:'PDF → Markdown', group:'convert-from', cat:'convert',  status:'live',    icon:'md',   output:'Markdown', desc:'Markdown-friendly content.' },
  { slug:'pdf-to-html',     title:'PDF → HTML',     group:'convert-from', cat:'convert',  status:'live',    icon:'html', output:'HTML',     desc:'Web-ready HTML output.' },

  // CONVERT TO PDF
  { slug:'word-to-pdf',     title:'Word → PDF',     group:'convert-to',   cat:'convert',  status:'beta',    icon:'docx', output:'PDF', desc:'Convert .docx into clean PDF.', popular:true },
  { slug:'excel-to-pdf',    title:'Excel → PDF',    group:'convert-to',   cat:'convert',  status:'beta',    icon:'xlsx', output:'PDF', desc:'Spreadsheets to PDF reports.' },
  { slug:'ppt-to-pdf',      title:'PPT → PDF',      group:'convert-to',   cat:'convert',  status:'beta',    icon:'pptx', output:'PDF', desc:'Decks to PDFs.' },
  { slug:'jpg-to-pdf',      title:'JPG → PDF',      group:'convert-to',   cat:'convert',  status:'live',    icon:'jpg',  output:'PDF', desc:'Combine JPGs into a PDF.', popular:true },
  // html-to-pdf + markdown-to-pdf need xhtml2pdf (Cairo). pdf-ocr needs tesseract. Not on Vercel.
  { slug:'html-to-pdf',     title:'HTML → PDF',     group:'convert-to',   cat:'convert',  status:'beta',    icon:'html', output:'PDF',            desc:'Render HTML into PDF.' },
  { slug:'markdown-to-pdf', title:'Markdown → PDF', group:'convert-to',   cat:'convert',  status:'beta',    icon:'md',   output:'PDF',            desc:'Markdown to final PDF.' },
  { slug:'pdf-ocr',         title:'PDF OCR',        group:'convert-to',   cat:'convert',  status:'beta',    icon:'ocr',  output:'Searchable PDF', desc:'Make scanned PDFs searchable.' },

  // VIEW & EDIT
  { slug:'edit-pdf',        title:'Edit PDF',        group:'edit',  cat:'edit',  status:'live',    icon:'pencil', output:'PDF', maxFileSizeMB:25,
    desc:'Change, add, or remove PDF text in your browser.',
    steps:['Choose an unlocked, unsigned PDF','Select text or add a line, then preview and apply','Download the edited copy'] },
  { slug:'pdf-annotator',   title:'Annotator',       group:'edit',  cat:'edit',  status:'beta',    icon:'pen',    output:'Annotated PDF', desc:'Comments, highlights, and callouts.' },
  { slug:'pdf-reader',      title:'Reader',          group:'edit',  cat:'edit',  status:'beta',    icon:'book',   output:'Reader view', desc:'Focused reading experience.' },
  { slug:'number-pages',    title:'Number Pages',    group:'edit',  cat:'edit',  status:'live',    icon:'hash',   output:'PDF',         desc:'Add running page numbers.' },
  { slug:'crop-pdf',        title:'Crop PDF',        group:'edit',  cat:'edit',  status:'live',    icon:'crop',   output:'PDF',         desc:'Crop edges and reset trim.' },
  { slug:'redact-pdf',      title:'Redact PDF',      group:'edit',  cat:'edit',  status:'live',    icon:'redact', output:'Redacted PDF', desc:'Permanently remove sensitive content.' },
  { slug:'watermark-pdf',   title:'Watermark PDF',   group:'edit',  cat:'edit',  status:'live',    icon:'water',  output:'PDF',         desc:'Brand, legal, and draft watermarks.' },
  { slug:'pdf-form-filler', title:'Form Filler',     group:'edit',  cat:'edit',  status:'live',    icon:'form',   output:'PDF',         desc:'Fill forms and flatten to PDF.' },

  // SIGN & SECURE
  { slug:'sign-pdf',           title:'Sign PDF',          group:'sign', cat:'sign', status:'live',    icon:'sig',    output:'Signed PDF',    desc:'Add signatures cleanly.', popular:true },
  { slug:'request-signatures', title:'Request Signatures',group:'sign', cat:'sign', status:'beta',    icon:'send',   output:'Signature link', desc:'Route documents for signature.' },
  { slug:'unlock-pdf',         title:'Unlock PDF',        group:'sign', cat:'sign', status:'live',    icon:'unlock', output:'PDF',           desc:'Remove access restrictions when allowed.' },
  { slug:'protect-pdf',        title:'Protect PDF',       group:'sign', cat:'sign', status:'live',    icon:'lock',   output:'Protected PDF', desc:'Add password and protection layers.' },
  { slug:'flatten-pdf',        title:'Flatten PDF',       group:'sign', cat:'sign', status:'live',    icon:'layers', output:'PDF',           desc:'Flatten annotations and interactive layers.' },

  // PROOF
  { slug:'text-inspection',      title:'Text Inspection',   group:'proof', cat:'proof', status:'live', pin:true, icon:'aa',     output:'Report', desc:'Hidden chars, normalize whitespace, typography.', popular:true },
  { slug:'inspect-hidden',       title:'Hidden Characters', group:'proof', cat:'proof', status:'live',    icon:'zw',     output:'Report', desc:'Zero-width, bidi, suspicious glyphs.' },
  { slug:'normalize-whitespace', title:'Normalize Space',   group:'proof', cat:'proof', status:'live',    icon:'space',  output:'Text',   desc:'Review and normalize whitespace.' },
  { slug:'review-typography',    title:'Typography Review', group:'proof', cat:'proof', status:'live',    icon:'quote',  output:'Report', desc:'Check typographic replacements.' },
  { slug:'export-cleanup-report',title:'Cleanup Report',    group:'proof', cat:'proof', status:'live',    icon:'report', output:'Report', desc:'Export findings and choices.' },

  // AI — kept as beta so live-only mode hides them. See tool_registry.py.
  { slug:'ai-pdf-assistant',  title:'AI Assistant',   group:'ai', cat:'ai', status:'beta',    icon:'ai',   output:'Chat',    desc:'Work with PDFs via a chat assistant.' },
  { slug:'chat-with-pdf',     title:'Chat with PDF',  group:'ai', cat:'ai', status:'beta',    icon:'chat', output:'Chat',    desc:'Ask questions against a document.' },
  { slug:'ai-pdf-summarizer', title:'Summarize PDF',  group:'ai', cat:'ai', status:'beta',    icon:'sum',  output:'Summary', desc:'Executive summaries from long PDFs.' },
  { slug:'translate-pdf',     title:'Translate PDF',  group:'ai', cat:'ai', status:'beta',    icon:'globe',output:'Translated PDF', desc:'Translate PDFs to other languages.' },

  // WORKFLOW
  { slug:'project-intake',    title:'Project Intake',    group:'workflow', cat:'workflow', status:'planned', icon:'inbox', output:'Project',  desc:'Capture source files and project setup.' },
  { slug:'review-queue',      title:'Review Queue',      group:'workflow', cat:'workflow', status:'planned', icon:'stack', output:'Queue',    desc:'Centralize review passes and checkpoints.' },
  { slug:'delivery-center',   title:'Delivery Center',   group:'workflow', cat:'workflow', status:'planned', icon:'box',   output:'Bundle',   desc:'Package final outputs and delivery.' },
  { slug:'standards-library', title:'Standards Library', group:'workflow', cat:'workflow', status:'planned', icon:'ruler', output:'Library',  desc:'Style guides, QA rules, reusable standards.' },
  { slug:'publishing-hub',    title:'Publishing Hub',    group:'workflow', cat:'workflow', status:'planned', icon:'feed',  output:'Channel',  desc:'Publishing-ready exports and distribution.' },
];

window.PM_CATEGORIES = CATEGORIES;
window.PM_GROUPS = GROUPS;
window.PM_TOOLS = TOOLS;
window.PM_HUB_MAX_FILE_SIZE_MB = HUB_MAX_FILE_SIZE_MB;
window.PM_HUB_DEFAULT_UPDATED_AT = CATALOG_UPDATED_AT;
