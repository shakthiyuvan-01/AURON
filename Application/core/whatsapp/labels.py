"""What WhatsApp calls the controls AURON needs, in the languages it is shown in.

Names are compared by their words (names.words), so case, accents and direction
marks do not matter. A language that is missing here still works through the layout
of the conversation header (see screen.py).
"""
from __future__ import annotations

from core.whatsapp.names import words

VOICE, VIDEO, CALL, END, START, OTHER = "voice", "video", "call", "end", "start", "other"

_NAMES = {
    VIDEO: """
        video call | start video call | videollamada | llamada de video | chamada de vídeo | videochamada | ligação de vídeo
        appel vidéo | videoanruf | videochiamata | videogesprek | video-oproep | videosamtal | videosamtale | videoopkald
        videoanrop | videopuhelu | połączenie wideo | rozmowa wideo | videohovor | video hovor | videohívás | apel video
        görüntülü arama | görüntülü ara | видеозвонок | відеодзвінок | відеовиклик | видео разговор | βιντεοκλήση
        مكالمة فيديو | تماس تصویری | ویڈیو کال | שיחת וידאו | वीडियो कॉल | विडिओ कॉल | ভিডিও কল | வீடியோ அழைப்பு
        వీడియో కాల్ | ವೀಡಿಯೊ ಕರೆ | വീഡിയോ കോൾ | વીડિઓ કૉલ | ਵੀਡੀਓ ਕਾਲ | panggilan video | cuộc gọi video | gọi video
        วิดีโอคอล | การโทรวิดีโอ | 视频通话 | 視訊通話 | 視像通話 | ビデオ通話 | 영상 통화 | 영상통화""",
    VOICE: """
        voice call | audio call | start voice call | llamada | llamada de voz | chamada de voz | ligação de voz | appel vocal | appel audio
        sprachanruf | chiamata vocale | chiamata | spraakoproep | audiogesprek | röstsamtal | taleanrop | taleopkald | stemmeopkald
        äänipuhelu | połączenie głosowe | rozmowa głosowa | hlasový hovor | hanghívás | apel vocal | apel audio
        sesli arama | sesli ara | аудиозвонок | голосовой звонок | аудіодзвінок | аудіовиклик | голосовий виклик | φωνητική κλήση
        مكالمة صوتية | تماس صوتی | وائس کال | שיחה קולית | वॉइस कॉल | व्हॉइस कॉल | ভয়েস কল | குரல் அழைப்பு
        వాయిస్ కాల్ | ಧ್ವನಿ ಕರೆ | വോയ്‌സ് കോൾ | વૉઇસ કૉલ | ਵੌਇਸ ਕਾਲ | panggilan suara | cuộc gọi thoại | gọi thoại
        การโทรด้วยเสียง | โทรด้วยเสียง | 语音通话 | 語音通話 | 音声通話 | 음성 통화 | 음성통화""",
    CALL: """
        call | llamar | ligar | appeler | anrufen | anruf | chiama | bellen | ring | ring upp | soita | zadzwoń | zavolat | hívás
        apelează | позвонить | зателефонувати | κλήση | اتصال | تماس | کال کریں | התקשר | कॉल करें | कॉल | কল করুন | அழை | అழைப்பு
        కాల్ చేయండి | കോൾ | panggil | telepon | gọi | โทร | 呼叫 | 通话 | 通話 | 撥打 | 発信 | 통화 | 전화""",
    END: """
        end call | hang up | leave call | end | finalizar llamada | colgar | terminar llamada | encerrar chamada | encerrar ligação | desligar
        terminer l'appel | raccrocher | mettre fin à l'appel | anruf beenden | auflegen | termina chiamata | riaggancia | gesprek beëindigen
        oproep beëindigen | ophangen | avsluta samtal | lägg på | avslutt samtale | afslut opkald | læg på | lopeta puhelu | zakończ połączenie
        ukončit hovor | hívás befejezése | încheie apelul | aramayı bitir | aramayı sonlandır | завершить звонок | завершить вызов
        завершити виклик | завершити дзвінок | τερματισμός κλήσης | إنهاء المكالمة | پایان تماس | کال ختم کریں | סיום השיחה | סיים שיחה
        कॉल समाप्त करें | कॉल खत्म करें | কল শেষ করুন | அழைப்பை முடி | కాల్ ముగించండి | ಕರೆ ಕೊನೆಗೊಳಿಸಿ | കോൾ അവസാനിപ്പിക്കുക | akhiri panggilan
        kết thúc cuộc gọi | วางสาย | 结束通话 | 挂断 | 結束通話 | 掛斷 | 通話を終了 | 통화 종료""",
    START: """
        start call | call | iniciar llamada | llamar | iniciar chamada | ligar | démarrer l'appel | appeler | anruf starten | anrufen
        avvia chiamata | chiama | oproep starten | bellen | rozpocznij połączenie | aramayı başlat | начать звонок | позвонить
        بدء المكالمة | اتصال | कॉल शुरू करें | कॉल करें | அழைப்பைத் தொடங்கு | కాల్ ప్రారంభించండి | mulai panggilan | bắt đầu cuộc gọi
        เริ่มการโทร | 开始通话 | 呼叫 | 開始通話 | 通話を開始 | 発信 | 통화 시작""",
    # Buttons that share the header with the call buttons and must never be taken for one.
    OTHER: """
        search | menu | more options | more | buscar | menú | pesquisar | rechercher | suchen | menü | cerca | zoeken | sök | søk | søg | haku
        szukaj | hledat | keresés | caută | ara | поиск | меню | пошук | αναζήτηση | μενού | بحث | القائمة | جستجو | חיפוש | תפריט
        खोजें | मेन्यू | খুঁজুন | தேடு | వెతకండి | cari | tìm kiếm | ค้นหา | เมนู | 搜索 | 菜单 | 搜尋 | 選單 | 検索 | メニュー | 검색 | 메뉴
        profile details | contact info | close | minimize | maximize | restore | back""",
}
# Icons say the same in every language. WhatsApp Web names them in the page.
_ICONS = {
    VIDEO: ("video-call", "ic-videocam", "videocam", "video"),
    VOICE: ("audio-call", "voice-call", "ic-call", "call", "phone"),
    END: ("end-call", "call-end", "ic-call-end", "hangup"),
    OTHER: ("search", "menu", "ic-search", "ic-more-vert", "more-refreshed", "search-refreshed"),
}


def _spaceless(phrase: tuple[str, ...]) -> bool:
    """Chinese, Japanese and Thai do not put spaces between words."""
    return any("\u0e00" <= c <= "\u0e7f" or "\u3040" <= c <= "\u9fff" for word in phrase for c in word)


_PHRASES = {kind: sorted({words(name) for line in names.splitlines() for name in line.split("|") if name.strip()},
                         key=lambda phrase: -len("".join(phrase)))
            for kind, names in _NAMES.items()}


def says(name: str, kind: str, *, whole: bool = False) -> bool:
    """Does this control name say ``kind``? ``whole``: and nothing else."""
    spoken = words(name)
    if not spoken:
        return False
    if spoken in _PHRASES[kind]:
        return True
    if whole:
        return False
    for phrase in _PHRASES[kind]:
        if _spaceless(phrase):
            if "".join(phrase) in "".join(spoken):
                return True
        elif any(spoken[i:i + len(phrase)] == phrase for i in range(len(spoken) - len(phrase) + 1)):
            return True
    return False


def header_button(name: str, icon: str = "") -> str:
    """VIDEO, VOICE, CALL (one button for both), OTHER, or "" for a name AURON does not know."""
    icon = icon.strip().lower()
    for kind in (END, VIDEO, VOICE, OTHER):
        if icon and icon in _ICONS[kind]:
            return OTHER if kind == END else kind
    for kind in (VIDEO, VOICE):             # "Video call" also contains "call", so these go first
        if says(name, kind):
            return kind
    if says(name, OTHER, whole=True):
        return OTHER
    return CALL if says(name, CALL) else ""


def of_the_window(name: str) -> bool:
    """A button of the window's own title bar, not of WhatsApp."""
    return words(name) in (("minimize",), ("maximize",), ("restore",), ("close",))


def ends_call(name: str, icon: str = "") -> bool:
    return icon.strip().lower() in _ICONS[END] or says(name, END, whole=True)
