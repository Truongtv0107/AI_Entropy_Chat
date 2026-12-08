# Stateful Conversation Context

## Phân tích trước khi sửa

Ứng dụng đang chạy là `AI_chat_Entropy.py`, chứa hai module Python nhúng
`ENGINE_SOURCE` và `PANCAKE_SOURCE`, các trang HTML và các adapter kho hàng.
`README.md` và các bài kiểm thử cũ còn tham chiếu `app.py` đã không còn tồn tại.

Luồng Pancake hiện tại là polling → phân loại khách/nhân viên → theo dõi pending →
lưu bộ nhớ → nhiều nhánh trả lời độc lập → soạn nháp. Việc gửi là thao tác riêng.
SQLite có `conversation_memory`, `conversation_memory_messages`, `pending_orders`,
`consultation_sessions` và cơ sở dữ liệu tracking Pancake.

Các nguyên nhân đã xác định:

1. Quy tắc chọn model, hỏi sản phẩm, nâng cấp và tư vấn sử dụng các cách dò lịch sử
   khác nhau, dễ chọn nhầm model hoặc hỏi lại dữ kiện đã có.
2. Bộ nhớ chưa lưu rõ tập sản phẩm đang so sánh, thứ tự đã thảo luận, giá theo SKU
   và bằng chứng cho cách gọi gián tiếp.
3. Tin nhân viên và chatbot đều được gộp thành `assistant`.
4. Mỗi lần polling ghi lại cả hội thoại; phân tích bộ nhớ nằm trong transaction ghi.
5. Đồng bộ trước trả lời bị giới hạn trang; thứ tự ghép những đoạn không trùng
   chưa được kiểm chứng.
6. Log chỉ in tên exception, không có mã SQLite; bản chạy có log lỗi ghi readonly
   và lỗi Unicode khi in lỗi ra console không hỗ trợ tiếng Việt.

## Các giai đoạn và điều kiện hoàn tất

1. **Storage và chẩn đoán**: transaction ngắn, lưu phần thay đổi, migration bổ sung,
   lỗi lưu không làm hỏng việc đọc hộp thư; log không chứa nội dung khách hoặc khóa.
   Kiểm thử migration, readonly, dữ liệu không đổi và ghi đồng thời.
2. **Context Manager và Dialogue State**: trạng thái riêng theo conversation_id,
   actor khách/nhân viên/bot, resolver sản phẩm có bằng chứng, nhiều sản phẩm,
   ngân sách/nhu cầu/RAM/SSD/giá báo/trạng thái chốt và đổi máy.
   Kiểm thử từng quy tắc và tập đánh giá có nhãn.
3. **Tích hợp và đồng bộ**: dùng cùng resolver trong Demo và Pancake, đồng bộ tới
   mốc đã lưu trước khi soạn, chống trùng và khóa theo hội thoại, kiểm tra lại
   dữ liệu kho trước kết xuất. Không sửa giao diện nếu không cần.
4. **Hồi quy, tải và bàn giao**: hội thoại dài, restart, báo giá nhân viên, đổi máy,
   30 khách đồng thời, Product Context Accuracy và Intent Accuracy trên fixture
   tổng hợp. API ngoài được mock; không gửi đến khách thật.

## Git và dữ liệu

Nhánh triển khai: `codex/stateful-context-20261208`.
Đích: `Truongtv0107/AI_Entropy_chat`.
Không đưa `.env`, SQLite, cache, tệp API Pancake, log và dữ liệu hội thoại lên Git.
Kết quả thực tế và giới hạn được ghi vào báo cáo kiểm thử sau các giai đoạn.
