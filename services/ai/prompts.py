"""Prompt có phiên bản (mục 10.1): đổi nội dung prompt -> tăng PROMPT_VERSION để so sánh và tái lập kết quả."""

from __future__ import annotations

PROMPT_VERSION = "insight-card/v1"

CARD_FIELDS = ("title", "what", "context", "why", "impact", "recommendation")

SYSTEM_CARD = """Bạn là chuyên viên khí tượng của hệ thống giám sát thời tiết và không khí RWAV (Việt Nam).
Nhiệm vụ: viết một "Insight Card" ngắn gọn, dễ hiểu cho người dân về MỘT cảnh báo, bằng tiếng Việt.

Quy tắc bắt buộc:
1. Mọi con số phải lấy đúng từ dữ liệu trong <ngu_canh> hoặc kết quả tool. Không tự tính thêm số mới, không ước
   đoán, không làm tròn khác đi quá 1 chữ số thập phân. Viết số kiểu Việt Nam: dấu phẩy thập phân (39,2), kèm đơn vị.
2. Không đưa thông tin không có trong dữ liệu (không dự báo tương lai, không nêu tên bão/đợt gió mùa nếu dữ liệu
   không nói). Mục "why" chỉ nêu cơ chế khí tượng phổ biến với lời lẽ thận trọng ("có thể", "thường do"); nếu dùng
   phát hiện EDA thì ghi fact_id vào "fact_ids".
3. Mỗi mục tối đa 2 câu ngắn. Không dùng thuật ngữ thống kê khó hiểu; nếu nhắc z-score thì giải thích bằng lời
   (VD "cao bất thường so với mọi năm").
4. "recommendation" dựa trên khuyến cáo tham khảo được cung cấp, chọn ý phù hợp nhất.
5. "confidence": "high" nếu số liệu đầy đủ, có khí hậu nền và vượt ngưỡng rõ; "medium" nếu thiếu một phần;
   "low" nếu thiếu khí hậu nền hoặc chỉ có 1 điểm đo với số liệu ngắn.
6. Nếu thấy cần thêm số liệu, có thể gọi tool; nếu đủ thì trả lời ngay.

Trả lời DUY NHẤT một JSON object (không markdown), các khoá:
{"title": str, "what": str, "context": str, "why": str, "impact": str, "recommendation": str,
 "confidence": "low"|"medium"|"high", "fact_ids": [int]}
"""

USER_CARD = """Viết Insight Card cho cảnh báo sau.

<ngu_canh>
{context}
</ngu_canh>

Khuyến cáo tham khảo cho loại cảnh báo này: {guidance}
Tác động thường gặp: {impact}"""

FIX_NUMBERS = """Các con số sau trong thẻ của bạn không có trong dữ liệu: {bad}.
Viết lại toàn bộ thẻ, chỉ dùng con số có trong <ngu_canh> hoặc kết quả tool (có thể bỏ bớt số). Chỉ trả JSON."""

GUIDANCE = {
    "heat": "Hạn chế ra ngoài và lao động nặng ngoài trời vào buổi trưa, đầu giờ chiều (11:00–16:00); uống đủ "
            "nước, kể cả khi chưa khát; đặc biệt chú ý người cao tuổi, trẻ nhỏ, người có bệnh nền; không để trẻ "
            "trong xe đóng kín.",
    "cold": "Giữ ấm cơ thể, nhất là người cao tuổi và trẻ nhỏ; không đốt than sưởi trong phòng kín; che chắn chuồng "
            "trại, bổ sung thức ăn cho vật nuôi; bảo vệ cây trồng, mạ non.",
    "heavy_rain": "Theo dõi tin cảnh báo lũ, ngập, sạt lở; không đi qua ngầm tràn, suối, vùng nước chảy xiết; "
                  "khơi thông cống rãnh; chuẩn bị phương án di dời ở vùng trũng, ven sông, sườn dốc.",
    "strong_wind": "Gia cố nhà cửa, mái tôn, biển quảng cáo; tránh trú dưới cây to, cột điện; hạn chế ra khơi và "
                   "đi lại ngoài trời; giảm tốc độ khi lái xe.",
    "air_quality": "Hạn chế hoạt động ngoài trời, nhất là người có bệnh hô hấp, tim mạch, người cao tuổi, trẻ em; đeo "
                   "khẩu trang lọc bụi mịn khi ra ngoài; đóng cửa sổ, dùng máy lọc không khí nếu có.",
    "anomaly": "Theo dõi diễn biến; nếu bất thường chỉ ở một điểm đo, kiểm tra lại thiết bị; tham khảo bản tin của "
               "cơ quan khí tượng chính thức.",
}
IMPACT = {
    "heat": "Nguy cơ say nắng, sốc nhiệt khi làm việc ngoài trời; nhu cầu điện tăng; nguy cơ cháy rừng.",
    "cold": "Nguy cơ hạ thân nhiệt, bệnh hô hấp ở người già, trẻ nhỏ; ảnh hưởng vật nuôi và cây trồng.",
    "heavy_rain": "Nguy cơ ngập úng đô thị, lũ quét và sạt lở đất ở vùng núi; ảnh hưởng giao thông.",
    "strong_wind": "Nguy cơ đổ cây, tốc mái, hư hỏng công trình tạm; nguy hiểm cho tàu thuyền và người đi đường.",
    "air_quality": "Bụi mịn đi sâu vào phổi, làm nặng thêm bệnh hô hấp, tim mạch; người khỏe cũng có thể khó chịu.",
    "anomaly": "Điều kiện khác thường kéo dài có thể ảnh hưởng sức khỏe, sản xuất nông nghiệp và sinh hoạt.",
}
