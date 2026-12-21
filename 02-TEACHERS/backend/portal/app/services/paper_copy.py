"""Classroom activity labels shared by the editor, library and printable view."""
from functools import lru_cache

from jinja2.utils import htmlsafe_json_dumps

from ..i18n import LOCALES, current_locale


def at(key):
    return LABELS.get(key, {}).get(current_locale(), key)


@lru_cache(maxsize=len(LOCALES) + 1)
def browse_copy(locale=None):
    """Cache only static labels. Native navigation reloads the page on language changes."""
    languages = (locale,) if locale in LOCALES else LOCALES
    rows = {key: {code: translations.get(code, key) for code in languages}
            for key, translations in _BROWSE.items()}
    # Same script-safe escaping as Jinja's tojson. Keep multibyte scripts as UTF-8.
    return htmlsafe_json_dumps(rows, ensure_ascii=False, separators=(",", ":"))


def _row(tw, es, ru, vi, th, ms, ko, ja, cn):
    # Keep the translation columns in the same order as i18n.LOCALES after English.
    return {"zh-TW": tw, "es": es, "ru": ru, "vi": vi, "th": th,
            "ms-MY": ms, "ko": ko, "ja": ja, "zh-Hans": cn}


_BROWSE = {
    "Review case study": _row("檢視個案研究", "Revisar el caso práctico", "Проверить учебный кейс",
        "Xem lại tình huống", "ตรวจทานกรณีศึกษา", "Semak kajian kes",
        "사례 연구 검토", "ケーススタディを確認", "审核案例研究"),
    "1 activity": _row("1 項活動", "1 actividad", "1 задание", "1 hoạt động", "1 กิจกรรม",
                       "1 aktiviti", "활동 1개", "アクティビティ 1 件", "1 项活动"),
    "{count} activities": _row("{count} 項活動", "{count} actividades", "Заданий — {count}",
        "{count} hoạt động", "{count} กิจกรรม", "{count} aktiviti", "활동 {count}개",
        "アクティビティ {count} 件", "{count} 项活动"),
    "Paper & Whiteboard Activities": _row(
        "紙筆與白板活動", "Actividades con papel y pizarra", "Задания на бумаге и у доски",
        "Hoạt động với giấy và bảng trắng", "กิจกรรมบนกระดาษและไวท์บอร์ด", "Aktiviti kertas dan papan putih",
        "종이와 화이트보드 활동", "紙とホワイトボードを使う活動", "纸笔与白板活动",
    ),
    "Pen and paper": _row(
        "紙筆活動", "Papel y lápiz", "На бумаге", "Giấy và bút", "กระดาษและปากกา", "Pen dan kertas", "종이와 필기구",
        "紙とペン", "纸笔活动",
    ),
    "Whiteboard": _row(
        "白板活動", "Pizarra", "У доски", "Bảng trắng", "ไวท์บอร์ด", "Papan putih", "화이트보드", "ホワイトボード", "白板活动",
    ),
    "Speaking": _row(
        "口說練習", "Expresión oral", "Устная практика", "Luyện nói", "ฝึกพูด", "Latihan bertutur", "말하기", "スピーキング",
        "口语练习",
    ),
    "Traditional games": _row(
        "傳統遊戲", "Juegos tradicionales", "Традиционные игры", "Trò chơi truyền thống", "เกมดั้งเดิม",
        "Permainan tradisional", "전통 놀이", "昔ながらの遊び", "传统游戏",
    ),
    "Case studies": _row(
        "案例討論", "Estudios de caso", "Разбор ситуаций", "Phân tích tình huống", "กรณีศึกษา", "Kajian kes",
        "사례 연구", "事例研究", "案例分析",
    ),
    "No devices required": _row(
        "不需電子裝置", "Sin dispositivos electrónicos", "Без гаджетов", "Không cần thiết bị điện tử",
        "ไม่ต้องใช้อุปกรณ์อิเล็กทรอนิกส์", "Tanpa peranti elektronik", "전자 기기 없이 진행", "端末不要", "无需电子设备",
    ),
    "Upload an activity": _row(
        "上傳活動", "Subir una actividad", "Добавить задание", "Đăng hoạt động", "อัปโหลดกิจกรรม",
        "Muat naik aktiviti", "활동 올리기", "活動を投稿", "上传活动",
    ),
    "Browse activities": _row(
        "瀏覽活動", "Explorar actividades", "Все задания", "Xem các hoạt động", "ดูกิจกรรมทั้งหมด",
        "Lihat semua aktiviti", "활동 둘러보기", "活動を探す", "浏览活动",
    ),
    "Search activities": _row(
        "搜尋活動", "Buscar actividades", "Поиск заданий", "Tìm hoạt động", "ค้นหากิจกรรม", "Cari aktiviti",
        "활동 검색", "活動を検索", "搜索活动",
    ),
    "All formats": _row(
        "所有形式", "Todos los formatos", "Все форматы", "Mọi hình thức", "ทุกรูปแบบ", "Semua format", "모든 유형",
        "すべての形式", "所有形式",
    ),
    "No activities yet": _row(
        "目前還沒有活動", "Todavía no hay actividades", "Заданий пока нет", "Chưa có hoạt động nào", "ยังไม่มีกิจกรรม",
        "Belum ada aktiviti", "아직 활동이 없습니다", "まだ活動がありません", "暂无活动",
    ),
    "No matching activities": _row(
        "找不到符合條件的活動", "No se encontraron actividades", "Подходящих заданий нет",
        "Không tìm thấy hoạt động phù hợp", "ไม่พบกิจกรรมที่ตรงกัน", "Tiada aktiviti yang sepadan",
        "조건에 맞는 활동이 없습니다", "条件に合う活動がありません", "未找到符合条件的活动",
    ),
    "Find everything you need to run each activity right here.": _row(
        "帶領每個活動所需的資料都在這裡。", "Aquí tienes todo lo necesario para realizar cada actividad.",
        "Здесь есть всё, что нужно для проведения каждого занятия.",
        "Mọi nội dung cần để tổ chức từng hoạt động đều có ở đây.",
        "ทุกอย่างที่ต้องใช้ในการจัดแต่ละกิจกรรมอยู่ที่นี่แล้ว",
        "Semua yang diperlukan untuk menjalankan setiap aktiviti ada di sini.",
        "각 활동을 진행하는 데 필요한 내용을 여기에서 모두 확인하세요.", "それぞれの活動に必要な情報がすべてここにそろっています。", "开展每项活动所需的资料都在这里。",
    ),
    "Showing {count} of {total} activities": _row(
        "共 {total} 個活動，已顯示 {count} 個", "Se muestran {count} de {total} actividades",
        "Показано {count} из {total}", "Đang hiển thị {count} trong số {total} hoạt động",
        "แสดง {count} จาก {total} กิจกรรม", "Memaparkan {count} daripada {total} aktiviti",
        "전체 활동 {total}개 중 {count}개 표시", "全{total}件の活動のうち{count}件を表示中", "共 {total} 项活动，已显示 {count} 项",
    ),
    "Show more activities": _row(
        "顯示更多活動", "Ver más actividades", "Показать ещё задания", "Xem thêm hoạt động", "แสดงกิจกรรมเพิ่มเติม",
        "Tunjukkan lebih banyak aktiviti", "활동 더 보기", "活動をもっと見る", "显示更多活动",
    ),
    "Loading activities…": _row(
        "正在載入活動…", "Cargando actividades…", "Загружаем задания…", "Đang tải hoạt động…", "กำลังโหลดกิจกรรม…",
        "Memuatkan aktiviti…", "활동을 불러오는 중…", "活動を読み込み中…", "正在加载活动…",
    ),
    "{count} min": _row(
        "{count} 分鐘", "{count} min", "{count} мин", "{count} phút", "{count} นาที", "{count} min", "{count}분",
        "{count}分", "{count} 分钟",
    ),
    "Sort activities": _row(
        "活動排序", "Ordenar actividades", "Сортировка заданий", "Sắp xếp hoạt động", "จัดเรียงกิจกรรม",
        "Isih aktiviti", "활동 정렬", "活動を並べ替え", "活动排序",
    ),
    "Activity format": _row(
        "活動形式", "Formato de la actividad", "Формат задания", "Hình thức hoạt động", "รูปแบบกิจกรรม",
        "Format aktiviti", "활동 유형", "活動形式", "活动形式",
    ),
    "Open activity": _row(
        "開啟活動", "Abrir actividad", "Открыть задание", "Mở hoạt động", "เปิดกิจกรรม", "Buka aktiviti", "활동 열기",
        "活動を開く", "打开活动",
    ),
    "Edit activity": _row(
        "編輯活動", "Editar actividad", "Изменить задание", "Chỉnh sửa hoạt động", "แก้ไขกิจกรรม", "Edit aktiviti",
        "활동 수정", "活動を編集", "编辑活动",
    ),
    "Print activity": _row(
        "列印活動", "Imprimir actividad", "Распечатать задание", "In hoạt động", "พิมพ์กิจกรรม", "Cetak aktiviti",
        "활동 인쇄", "活動を印刷", "打印活动",
    ),
    "Print questions": _row(
        "列印題目", "Imprimir preguntas", "Распечатать вопросы", "In câu hỏi", "พิมพ์คำถาม", "Cetak soalan",
        "문제 인쇄", "問題を印刷", "打印题目",
    ),
    "Learning objective": _row(
        "學習目標", "Objetivo de aprendizaje", "Цель обучения", "Mục tiêu học tập", "จุดประสงค์การเรียนรู้",
        "Objektif pembelajaran", "학습 목표", "学習目標", "学习目标",
    ),
    "How to play": _row(
        "活動玩法", "Cómo se juega", "Как играть", "Cách chơi", "วิธีเล่น", "Cara bermain", "진행 방법", "遊び方", "活动玩法",
    ),
    "Questions or board text": _row(
        "題目或板書內容", "Preguntas o texto para la pizarra", "Вопросы или текст для доски",
        "Câu hỏi hoặc nội dung viết bảng", "คำถามหรือข้อความบนกระดาน",
        "Soalan atau teks untuk ditulis pada papan", "문제 또는 판서 내용", "問題または板書する内容", "题目或板书内容",
    ),
    "Answers and scoring": _row(
        "答案與計分方式", "Respuestas y puntuación", "Ответы и подсчёт баллов", "Đáp án và cách tính điểm",
        "เฉลยและวิธีให้คะแนน", "Jawapan dan pemarkahan", "정답과 채점 방법", "解答と採点方法", "答案与计分方式",
    ),
    "Students": _row(
        "學生人數", "Estudiantes", "Ученики", "Học sinh", "นักเรียน", "Murid", "학생 수", "参加人数", "学生人数",
    ),
    "Prep time": _row(
        "準備時間", "Preparación", "Подготовка", "Thời gian chuẩn bị", "เวลาเตรียม", "Masa persediaan", "준비 시간",
        "準備時間", "准备时间",
    ),
    "Duration": _row(
        "活動時間", "Duración", "Длительность", "Thời lượng", "ระยะเวลา", "Tempoh", "활동 시간", "所要時間", "活动时长",
    ),
    "Materials": _row(
        "所需材料", "Materiales", "Материалы", "Vật dụng cần chuẩn bị", "วัสดุอุปกรณ์", "Bahan", "준비물", "用意するもの",
        "所需材料",
    ),
    "min": _row(
        "分鐘", "min", "мин", "phút", "นาที", "min", "분", "分", "分钟",
    ),
    "Activity saved.": _row(
        "活動已儲存。", "Actividad guardada.", "Задание сохранено.", "Đã lưu hoạt động.", "บันทึกกิจกรรมแล้ว",
        "Aktiviti disimpan.", "활동을 저장했습니다.", "活動を保存しました。", "活动已保存。",
    ),
    "Activity published.": _row(
        "活動已發布。", "Actividad publicada.", "Задание опубликовано.", "Đã đăng hoạt động.", "เผยแพร่กิจกรรมแล้ว",
        "Aktiviti diterbitkan.", "활동을 게시했습니다.", "活動を公開しました。", "活动已发布。",
    ),
    "Activity unpublished.": _row(
        "活動已取消發布。", "Se ha retirado la actividad de la vista pública.", "Задание снято с публикации.",
        "Đã gỡ hoạt động khỏi chế độ công khai.", "ยกเลิกการเผยแพร่กิจกรรมแล้ว",
        "Penerbitan aktiviti dibatalkan.", "활동을 비공개로 전환했습니다.", "活動を非公開にしました。", "活动已取消发布。",
    ),
    "Your activities": _row(
        "你的活動", "Tus actividades", "Ваши задания", "Hoạt động của bạn", "กิจกรรมของคุณ", "Aktiviti anda",
        "내 활동", "自分の活動", "你的活动",
    ),
    "Show questions": _row(
        "顯示題目", "Mostrar preguntas", "Показать вопросы", "Hiện câu hỏi", "แสดงคำถาม", "Tunjukkan soalan",
        "문제 보기", "問題を表示", "显示题目",
    ),
    "Close": _row(
        "關閉", "Cerrar", "Закрыть", "Đóng", "ปิด", "Tutup", "닫기", "閉じる", "关闭",
    ),
    "This activity has changed. Refresh before editing.": _row(
        "活動內容已變更。請重新整理頁面後再編輯。", "La actividad ha cambiado. Actualiza la página antes de editarla.",
        "Задание изменилось. Обновите страницу перед редактированием.",
        "Hoạt động này đã thay đổi. Hãy tải lại trang trước khi chỉnh sửa.",
        "กิจกรรมนี้มีการเปลี่ยนแปลง โปรดรีเฟรชหน้าก่อนแก้ไข",
        "Aktiviti ini telah berubah. Muat semula halaman sebelum mengedit.",
        "활동이 변경되었습니다. 수정하기 전에 페이지를 새로고침하세요.", "活動が更新されました。ページを再読み込みしてから編集してください。", "活动内容已更改。请刷新页面后再编辑。",
    ),
    "Finish the activity before publishing.": _row(
        "請先填妥活動內容再發布。", "Completa la actividad antes de publicarla.",
        "Заполните задание целиком перед публикацией.", "Hãy điền đầy đủ nội dung hoạt động trước khi đăng.",
        "โปรดกรอกข้อมูลกิจกรรมให้ครบก่อนเผยแพร่", "Lengkapkan aktiviti sebelum diterbitkan.",
        "활동 내용을 모두 작성한 후 게시하세요.", "活動の内容をすべて入力してから公開してください。", "请先填完活动内容再发布。",
    ),
    "Format": _row(
        "形式", "Formato", "Формат", "Hình thức", "รูปแบบ", "Format", "유형", "形式", "形式",
    ),
    "Back to the activity": _row(
        "返回活動", "Volver a la actividad", "Вернуться к заданию", "Quay lại hoạt động", "กลับไปที่กิจกรรม",
        "Kembali ke aktiviti", "활동으로 돌아가기", "活動に戻る", "返回活动",
    ),
}

LABELS = {
    "This is a private draft. Publishing replaces the external link with the full activity and keeps your page address, credit and licence.": _row(
        "這是私人草稿。發布後，完整活動將取代外部連結。網址、作者和授權條款不變。",
        "Este borrador es privado. Al publicarlo, la actividad completa sustituirá al enlace externo. Se conservarán la dirección, la autoría y la licencia.",
        "Это личный черновик. После публикации задание заменит внешнюю ссылку. Адрес страницы, авторство и лицензия сохранятся.",
        "Đây là bản nháp riêng tư. Khi bạn đăng, toàn bộ hoạt động sẽ thay thế liên kết ngoài. Địa chỉ, tên tác giả và giấy phép vẫn giữ nguyên.",
        "นี่เป็นฉบับร่างส่วนตัว เมื่อเผยแพร่ กิจกรรมฉบับเต็มจะแทนที่ลิงก์ภายนอก โดยยังคงที่อยู่หน้าเว็บ ชื่อผู้เขียน และสัญญาอนุญาตเดิม",
        "Ini draf peribadi. Apabila diterbitkan, aktiviti penuh akan menggantikan pautan luar. Alamat halaman, kredit dan lesen anda kekal.",
        "비공개 초안입니다. 게시하면 외부 링크를 전체 활동으로 교체하고 페이지 주소, 작성자와 라이선스는 유지합니다.",
        "非公開の下書きです。公開すると外部リンクが活動の全文に置き換わります。ページのアドレス、作者名、ライセンスは変わりません。",
        "这是私人草稿。发布后，完整活动将取代外部链接。页面地址、作者署名和许可协议保持不变。"),
    **_BROWSE,
    "Create an activity": _row(
        "建立活動", "Crear una actividad", "Создать задание", "Tạo hoạt động", "สร้างกิจกรรม", "Cipta aktiviti",
        "활동 만들기", "活動を作成", "创建活动",
    ),
    "Include everything a teacher needs to run this activity here. Leave out links and student details.": _row(
        "請在這裡寫下老師帶領活動所需的所有內容。請勿加入連結或學生個資。",
        "Incluye aquí todo lo que necesita un docente para realizar la actividad. Omite los enlaces y los datos del alumnado.",
        "Укажите здесь всё, что понадобится учителю для проведения занятия. Не добавляйте ссылки и личные данные учеников.",
        "Hãy ghi đầy đủ những gì giáo viên cần để tổ chức hoạt động này. Không thêm đường liên kết hoặc thông tin cá nhân của học sinh.",
        "ใส่ทุกอย่างที่ครูต้องใช้ในการจัดกิจกรรมนี้ไว้ที่นี่ โปรดอย่าใส่ลิงก์หรือข้อมูลส่วนตัวของนักเรียน",
        "Sertakan di sini semua yang diperlukan oleh guru untuk menjalankan aktiviti ini. Jangan masukkan pautan atau maklumat peribadi murid.",
        "교사가 활동을 진행하는 데 필요한 내용을 여기에 모두 적어 주세요. 링크나 학생의 개인정보는 넣지 마세요.",
        "先生がこの活動を進めるために必要な内容をすべてここに記入してください。リンクや生徒の個人情報は含めないでください。", "请在这里写明老师开展活动所需的所有内容。请勿添加链接或学生个人信息。",
    ),
    "Activity details": _row(
        "活動資訊", "Datos de la actividad", "Сведения о задании", "Thông tin hoạt động", "รายละเอียดกิจกรรม",
        "Butiran aktiviti", "활동 정보", "活動の詳細", "活动详情",
    ),
    "Activity title": _row(
        "活動名稱", "Título de la actividad", "Название задания", "Tên hoạt động", "ชื่อกิจกรรม", "Tajuk aktiviti",
        "활동 제목", "活動名", "活动名称",
    ),
    "Word relay": _row(
        "詞語接龍", "Relevo de palabras", "Словесная эстафета", "Tiếp sức từ vựng", "เกมส่งต่อคำศัพท์",
        "Permainan sambung kata", "낱말 이어 쓰기", "言葉のリレー", "词语接龙",
    ),
    "What will students practise?": _row(
        "學生會練習什麼？", "¿Qué practicarán los estudiantes?", "Что будут отрабатывать ученики?",
        "Học sinh sẽ luyện tập điều gì?", "นักเรียนจะได้ฝึกอะไร", "Apakah yang akan dilatih oleh murid?",
        "학생들이 무엇을 연습하나요?", "生徒は何を練習しますか？", "学生将练习什么？",
    ),
    "8–24, in pairs": _row(
        "8–24 人，兩人一組", "8–24, en parejas", "8–24 человека, в парах", "8–24 học sinh, chia cặp",
        "8–24 คน จับคู่กัน", "8–24 murid, berpasangan", "8~24명, 2인 1조", "8～24人、2人1組", "8–24 人，两人一组",
    ),
    "A sheet of paper and a pencil per pair": _row(
        "每組一張紙和一支鉛筆", "Una hoja de papel y un lápiz por pareja", "Лист бумаги и карандаш на каждую пару",
        "Mỗi cặp một tờ giấy và một bút chì", "กระดาษ 1 แผ่นและดินสอ 1 แท่งต่อคู่",
        "Sehelai kertas dan sebatang pensel bagi setiap pasangan", "두 명당 종이 한 장과 연필 한 자루", "ペアごとに紙1枚と鉛筆1本",
        "每组一张纸和一支铅笔",
    ),
    "Steps": _row(
        "活動步驟", "Pasos", "Порядок действий", "Các bước", "ขั้นตอน", "Langkah-langkah", "진행 순서", "手順", "活动步骤",
    ),
    "Write one step per line, from setup to the final round.": _row(
        "從準備工作到最後一輪，每行寫一個步驟。", "Escribe un paso por línea, desde la preparación hasta la última ronda.",
        "Опишите по порядку все этапы от подготовки до последнего раунда. Каждый шаг начинайте с новой строки.",
        "Viết mỗi bước trên một dòng, từ khâu chuẩn bị đến vòng cuối cùng.",
        "เขียนขั้นตอนละหนึ่งบรรทัด ตั้งแต่การเตรียมกิจกรรมจนถึงรอบสุดท้าย",
        "Tulis satu langkah pada setiap baris, daripada persediaan hingga pusingan terakhir.",
        "준비부터 마지막 라운드까지 한 줄에 한 단계씩 적어 주세요.", "準備から最終ラウンドまで、1行に1つずつ手順を書いてください。", "从准备工作到最后一轮，每行写一个步骤。",
    ),
    "Write out the full exercise, including any words, prompts or examples students need.": _row(
        "請寫出完整練習，包含學生需要的詞語、提示或範例。",
        "Escribe el ejercicio completo con todas las palabras, indicaciones o ejemplos que necesiten los estudiantes.",
        "Приведите упражнение целиком, включая все нужные ученикам слова, подсказки и примеры.",
        "Viết đầy đủ bài tập, bao gồm các từ, gợi ý hoặc ví dụ mà học sinh cần.",
        "เขียนแบบฝึกหัดให้ครบถ้วน รวมทั้งคำศัพท์ คำชี้แนะ หรือตัวอย่างที่นักเรียนต้องใช้",
        "Tulis latihan penuh, termasuk perkataan, panduan atau contoh yang diperlukan oleh murid.",
        "학생에게 필요한 단어, 힌트, 예시를 포함해 문제 전체를 적어 주세요.", "生徒に必要な単語やヒント、例も含めて、問題の全文を書いてください。",
        "请写出完整的练习，包括学生需要的词语、提示或示例。",
    ),
    "Give an answer key, explain how to score or describe how to wrap up the activity.": _row(
        "請提供參考答案、說明計分方式，或描述如何為活動收尾。",
        "Incluye las soluciones, explica cómo asignar los puntos o indica cómo cerrar la actividad.",
        "Приведите ответы, объясните, как начислять баллы, или опишите, как подвести итоги.",
        "Cung cấp đáp án, giải thích cách tính điểm hoặc mô tả cách tổng kết hoạt động.",
        "ระบุเฉลย อธิบายวิธีให้คะแนน หรือบอกวิธีสรุปกิจกรรม",
        "Sertakan skema jawapan, terangkan cara memberikan markah atau huraikan cara mengakhiri aktiviti.",
        "모범 답안을 제시하거나 채점 방법 또는 활동을 마무리하는 방법을 설명해 주세요.", "解答例、採点方法、活動のまとめ方のいずれかを書いてください。",
        "请提供参考答案、说明计分方法，或介绍如何结束活动。",
    ),
    "Activity preview": _row(
        "活動預覽", "Vista previa de la actividad", "Предпросмотр задания", "Xem trước hoạt động",
        "ตัวอย่างกิจกรรม", "Pratonton aktiviti", "활동 미리보기", "活動のプレビュー", "活动预览",
    ),
    "I have the right to publish this activity and it contains no private student information.": _row(
        "我有權發布此活動，且內容不含學生的個人資料。",
        "Tengo derecho a publicar esta actividad y no incluye datos personales del alumnado.",
        "У меня есть право опубликовать это задание. Оно не содержит личных данных учеников.",
        "Tôi có quyền đăng hoạt động này và nội dung không chứa thông tin cá nhân của học sinh.",
        "ฉันมีสิทธิ์เผยแพร่กิจกรรมนี้และเนื้อหาไม่มีข้อมูลส่วนตัวของนักเรียน",
        "Saya berhak menerbitkan aktiviti ini dan kandungannya tidak mengandungi maklumat peribadi murid.",
        "저에게 이 활동을 게시할 권리가 있으며 내용에 학생의 개인정보가 포함되어 있지 않습니다.", "私にはこの活動を公開する権利があり、内容には生徒の個人情報が含まれていません。",
        "我有权发布此活动，且内容不含学生的个人信息。",
    ),
    "Publish activity": _row(
        "發布活動", "Publicar actividad", "Опубликовать задание", "Đăng hoạt động", "เผยแพร่กิจกรรม",
        "Terbitkan aktiviti", "활동 게시", "活動を公開", "发布活动",
    ),
    "Shorten the fields that exceed their limits.": _row(
        "請縮短超過字數上限的欄位內容。", "Acorta el texto de los campos que superan el límite.",
        "Сократите текст в полях, где превышен лимит символов.",
        "Rút ngắn nội dung ở các mục vượt quá giới hạn ký tự.",
        "โปรดย่อข้อความในช่องที่เกินจำนวนอักขระที่กำหนด",
        "Pendekkan teks dalam medan yang melebihi had aksara.", "글자 수 제한을 넘은 항목의 내용을 줄여 주세요.",
        "文字数の上限を超えた項目の文章を短くしてください。", "请缩短超出字数限制的字段内容。",
    ),
    "Include the objective, students, materials, steps, questions and answers.": _row(
        "請填寫學習目標、學生人數、所需材料、活動步驟、題目和答案。",
        "Incluye el objetivo, el número de estudiantes, los materiales, los pasos, las preguntas y las respuestas.",
        "Укажите цель, число учеников, материалы, этапы задания, вопросы и ответы.",
        "Điền mục tiêu, số học sinh, vật dụng, các bước, câu hỏi và đáp án.",
        "โปรดระบุจุดประสงค์ จำนวนนักเรียน วัสดุอุปกรณ์ ขั้นตอน คำถาม และเฉลย",
        "Sertakan objektif, bilangan murid, bahan, langkah-langkah, soalan dan jawapan.",
        "학습 목표, 학생 수, 준비물, 진행 순서, 문제와 정답을 모두 적어 주세요.", "学習目標、参加人数、用意するもの、手順、問題、解答を入力してください。",
        "请填写学习目标、学生人数、所需材料、活动步骤、题目和答案。",
    ),
    "Use at least 30 characters for the steps and 10 for the questions or board text.": _row(
        "活動步驟至少需 30 個字元，題目或板書內容至少需 10 個字元。",
        "Escribe al menos 30 caracteres en los pasos y 10 en las preguntas o el texto para la pizarra.",
        "Введите не менее 30 символов для описания шагов и не менее 10 для вопросов или текста на доске.",
        "Các bước cần ít nhất 30 ký tự. Câu hỏi hoặc nội dung viết bảng cần ít nhất 10 ký tự.",
        "เขียนขั้นตอนอย่างน้อย 30 ตัวอักษร และคำถามหรือข้อความบนกระดานอย่างน้อย 10 ตัวอักษร",
        "Gunakan sekurang-kurangnya 30 aksara untuk langkah-langkah dan 10 aksara untuk soalan atau teks pada papan.",
        "진행 순서는 30자 이상, 문제 또는 판서 내용은 10자 이상 작성해 주세요.", "手順は30文字以上、問題または板書する内容は10文字以上で入力してください。",
        "活动步骤至少需要 30 个字符，题目或板书内容至少需要 10 个字符。",
    ),
    "Choose an activity format.": _row(
        "請選擇活動形式。", "Elige un formato de actividad.", "Выберите формат задания.", "Chọn hình thức hoạt động.",
        "เลือกรูปแบบกิจกรรม", "Pilih format aktiviti.", "활동 유형을 선택하세요.", "活動形式を選択してください。", "请选择活动形式。",
    ),
    "Enter preparation and activity times in whole minutes.": _row(
        "請以整數分鐘填寫準備時間和活動時間。",
        "Indica el tiempo de preparación y la duración de la actividad en minutos enteros.",
        "Укажите время подготовки и длительность занятия в целых минутах.",
        "Hãy nhập số phút chuẩn bị và số phút hoạt động dưới dạng số nguyên.",
        "กรอกเวลาเตรียมและระยะเวลากิจกรรมเป็นจำนวนนาทีเต็ม",
        "Masukkan masa persediaan dan tempoh aktiviti dalam minit menggunakan nombor bulat.",
        "준비 시간과 활동 시간을 분 단위의 정수로 입력하세요.", "準備時間と活動時間は、分単位の整数で入力してください。", "请以整数分钟填写准备时间和活动时长。",
    ),
    "Include the full activity here. Remove links and HTML.": _row(
        "請在這裡填寫完整活動內容，並移除連結和 HTML 標籤。",
        "Escribe aquí la actividad completa. Elimina los enlaces y el código HTML.",
        "Внесите сюда задание целиком. Удалите ссылки и HTML-код.",
        "Hãy nhập toàn bộ nội dung hoạt động tại đây. Xóa các liên kết và mã HTML.",
        "ใส่เนื้อหากิจกรรมทั้งหมดไว้ที่นี่ แล้วลบลิงก์และโค้ด HTML ออก",
        "Sertakan aktiviti lengkap di sini. Alih keluar pautan dan kod HTML.",
        "활동의 전체 내용을 여기에 작성하고 링크와 HTML을 삭제해 주세요.", "活動の内容をすべてここに入力し、リンクやHTMLを削除してください。",
        "请在这里填写完整的活动内容，并移除链接和 HTML 代码。",
    ),
}
