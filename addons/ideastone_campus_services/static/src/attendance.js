/** @odoo-module **/

import {Component, onWillStart, useExternalListener, useState} from "@odoo/owl";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {applySyncResult, readQueue, writeQueue} from "./queue";

const TEXT = {
    en: {title:"Offline attendance", intro:"Load each roster while online. Marks are saved in this tab; keep it open until synchronization succeeds.",
        language:"Language", online:"Online", offline:"Offline — local drafts retained", select:"Attendance sheet", load:"Load roster", sync:"Submit saved attendance", pending:"Saved rosters", empty:"No draft sheets. Create an assigned attendance sheet in Take attendance, then return here.",
        present:"Present", absent:"Absent", late:"Late", excused:"Excused", student:"Student", status:"Mark", saved:"Saved in this tab", submitted:"Attendance submitted successfully.",
        reload:"Reload server roster and discard local marks", confirm:"Discard this roster's local marks and load the latest server version?", conflict:"Server attendance changed. Local marks are retained; review and reload before trying again.",
        storage:"Could not save locally. Keep this page open and check browser storage before leaving.", choose:"Choose a sheet", busy:"Working…", connected:"Connect to the server to load another roster."},
    ta: {title:"இணையமில்லா வருகைப் பதிவு", intro:"இணையம் உள்ளபோது மாணவர் பட்டியலை ஏற்றவும். பதிவுகள் இந்தத் தாவலில் சேமிக்கப்படும்; ஒத்திசைவு முடியும் வரை இதைத் திறந்து வைக்கவும்.",
        language:"மொழி", online:"இணைய இணைப்பு உள்ளது", offline:"இணையம் இல்லை — உள்ளூர் பதிவுகள் பாதுகாக்கப்பட்டுள்ளன", select:"வருகைப் பதிவேடு", load:"பட்டியலை ஏற்று", sync:"சேமித்த வருகையைச் சமர்ப்பி", pending:"சேமித்த பட்டியல்கள்", empty:"வரைவு பதிவேடுகள் இல்லை. வழக்கமான வருகைப் பக்கத்தில் உங்களுக்கான பதிவேட்டை உருவாக்கவும்.",
        present:"வருகை", absent:"வரவில்லை", late:"தாமதம்", excused:"அனுமதி", student:"மாணவர்", status:"பதிவு", saved:"இந்தத் தாவலில் சேமிக்கப்பட்டது", submitted:"வருகை வெற்றிகரமாகச் சமர்ப்பிக்கப்பட்டது.",
        reload:"உள்ளூர் பதிவுகளை நீக்கி சேவையகப் பட்டியலை மீண்டும் ஏற்று", confirm:"இந்தப் பட்டியலின் உள்ளூர் பதிவுகளை நீக்கி புதிய பட்டியலை ஏற்றவா?", conflict:"சேவையக வருகை மாறியுள்ளது. உள்ளூர் பதிவுகள் உள்ளன; சரிபார்த்து மீண்டும் ஏற்றவும்.",
        storage:"உள்ளூரில் சேமிக்க முடியவில்லை. பக்கத்தைத் திறந்து வைத்து உலாவி சேமிப்பகத்தைச் சரிபார்க்கவும்.", choose:"பதிவேட்டைத் தேர்ந்தெடு", busy:"செயல்படுகிறது…", connected:"மற்றொரு பட்டியலை ஏற்ற இணையத்துடன் இணையவும்."},
    hi: {title:"ऑफ़लाइन उपस्थिति", intro:"इंटरनेट उपलब्ध होने पर सूची लोड करें। अंक इस टैब में सहेजे जाते हैं; सिंक सफल होने तक इसे खुला रखें।",
        language:"भाषा", online:"ऑनलाइन", offline:"ऑफ़लाइन — स्थानीय रिकॉर्ड सुरक्षित हैं", select:"उपस्थिति पत्रक", load:"सूची लोड करें", sync:"सहेजी उपस्थिति जमा करें", pending:"सहेजी सूचियाँ", empty:"कोई ड्राफ़्ट पत्रक नहीं है। नियमित उपस्थिति पृष्ठ पर अपना पत्रक बनाएँ, फिर यहाँ लौटें।",
        present:"उपस्थित", absent:"अनुपस्थित", late:"देर से", excused:"अनुमति", student:"छात्र", status:"स्थिति", saved:"इस टैब में सहेजा गया", submitted:"उपस्थिति सफलतापूर्वक जमा हुई।",
        reload:"स्थानीय अंक हटाकर सर्वर की सूची लोड करें", confirm:"इस सूची के स्थानीय अंक हटाकर नवीनतम सूची लोड करें?", conflict:"सर्वर की उपस्थिति बदल गई है। स्थानीय अंक सुरक्षित हैं; जाँचकर सूची दोबारा लोड करें।",
        storage:"स्थानीय रूप से सहेजा नहीं जा सका। पृष्ठ खुला रखें और ब्राउज़र संग्रहण जाँचें।", choose:"पत्रक चुनें", busy:"काम जारी है…", connected:"दूसरी सूची लोड करने के लिए सर्वर से जुड़ें।"},
};
TEXT.en.limit = "Submit the saved rosters before loading more (100 rosters maximum).";
TEXT.ta.limit = "மேலும் ஏற்றும் முன் சேமித்த பட்டியல்களைச் சமர்ப்பிக்கவும் (அதிகபட்சம் 100 பட்டியல்கள்).";
TEXT.hi.limit = "और सूचियाँ लोड करने से पहले सहेजी सूचियाँ जमा करें (अधिकतम 100)।";

export class OfflineAttendance extends Component {
    static template = "ideastone_campus_services.OfflineAttendance";
    setup() {
        this.orm = useService("orm");
        this.state = useState({lang:"en", identity:null, sheets:[], queue:{}, selected:"", sheet:null, error:"", notice:"", busy:false, online:navigator.onLine});
        useExternalListener(window, "online", () => {this.state.online = true;});
        useExternalListener(window, "offline", () => {this.state.online = false;});
        onWillStart(async () => {
            try {
                const data = await this.orm.call("campus.offline.attendance", "sessions", []);
                this.state.identity = data.identity;
                this.state.sheets = data.sheets;
                this.state.queue = readQueue(sessionStorage, data.identity);
                for (const sheet of Object.values(this.state.queue)) {
                    if (!this.state.sheets.some(item => item.id === sheet.id)) this.state.sheets.push({id:sheet.id,label:sheet.label});
                }
            } catch (error) {this.state.identity = null;this.state.error = error.data?.message || error.message;}
        });
    }
    get text() {return TEXT[this.state.lang];}
    get pending() {return Object.keys(this.state.queue).length;}
    select(event) {this.state.selected = event.target.value; this.state.sheet = this.state.queue[this.state.selected] || null; this.state.notice = "";}
    mark(event) {
        const row = this.state.sheet.rows.find(item => item.id === Number(event.target.dataset.row));
        row.status = event.target.value;
        this.persist();
    }
    persist() {
        try {
            writeQueue(sessionStorage, this.state.identity, this.state.queue);
            this.state.notice = "saved";
            this.state.error = "";
            return true;
        } catch {this.state.error = this.text.storage;return false;}
    }
    async load(replace = false) {
        if (this.state.busy || !this.state.selected || !this.state.identity) return;
        if (!this.state.queue[this.state.selected] && this.pending >= 100) {this.state.error = this.text.limit;return;}
        if (replace && !window.confirm(this.text.confirm)) return;
        if (!replace && this.state.queue[this.state.selected]) {this.state.sheet = this.state.queue[this.state.selected];return;}
        this.state.busy = true;
        try {
            const sheet = await this.orm.call("campus.offline.attendance", "load", [Number(this.state.selected)]);
            this.state.queue[sheet.id] = sheet;
            this.state.sheet = sheet;
            this.persist();
        } catch (error) {this.state.error = error.data?.message || this.text.connected;}
        finally {this.state.busy = false;}
    }
    async sync() {
        if (this.state.busy || !this.state.identity || !this.persist()) return;
        this.state.busy = true;
        try {
            for (const sheet of Object.values(this.state.queue)) {
                const result = await this.orm.call("campus.offline.attendance", "sync", [sheet.id, sheet.version, sheet.rows.map(row => ({id:row.id,status:row.status}))]);
                if (result.status !== "submitted" || result.id !== sheet.id) {this.state.error = this.text.conflict;return;}
                const next = applySyncResult(this.state.queue, sheet.id, result);
                // If persisting the acknowledgement fails, leave the old queue for a safe retry.
                writeQueue(sessionStorage, this.state.identity, next);
                this.state.queue = next;
                if (this.state.sheet?.id === sheet.id) this.state.sheet = null;
            }
            this.state.error = "";this.state.notice = "submitted";
        } catch (error) {this.state.error = error.data?.message || this.text.offline;}
        finally {this.state.busy = false;}
    }
}
registry.category("actions").add("ideastone_campus_services.offline_attendance", OfflineAttendance);
