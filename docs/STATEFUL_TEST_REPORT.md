# Stateful Context — kết quả triển khai 2026-12-08

## File thay đổi

- `AI_chat_Entropy.py`: nối context manager vào Demo/Pancake, đồng bộ tới mốc đã
  lưu, metadata bản nháp, kiểm tra bản nháp trước gửi, provenance bot/nhân viên,
  log lỗi đã loại nội dung nhạy cảm; không đổi bố cục giao diện.
- `conversation_store.py`: lưu tăng dần, transaction ngắn, migration bổ sung,
  khóa theo hội thoại, kiểm tra revision, draft receipt và nguồn tin nhắn.
- `conversation_context.py`: resolver có bằng chứng, sản phẩm đang xem/đã trao
  đổi/đang so sánh, cách gọi gián tiếp, ngân sách/nhu cầu/RAM/SSD, giá theo SKU,
  intent và dialogue state.
- `tests/test_conversation_store.py`, `tests/test_conversation_context.py`,
  `tests/test_stateful_integration.py`: 22 kiểm thử mới.
- `tests/runtime_fixture.py`, `tests/test_app.py`, `tests/test_regressions.py`:
  sửa loader vì `app.py` đã không còn; tách unit test engine và integration test.
- `.gitignore`, `requirements.txt`, `README.md`, `docs/STATEFUL_CONTEXT.md`.

## Kết quả

- Giai đoạn storage: **6/6 đạt**.
- Context reducer: **9/9 đạt**.
- Integration: **7/7 đạt**, bao gồm hội thoại 352 tin, đổi máy, báo giá nhân viên,
  tồn kho thay đổi, khôi phục, chống nháp trùng/cũ và provenance.
- Tập có nhãn tổng hợp: Product Context Accuracy **16/16**; Intent Accuracy **16/16**.
  Đây là fixture tổng hợp, không phải tỷ lệ chính xác trên khách hàng thật.
- Tải 30 khách đồng thời, xử lý local không gọi API ngoài: lần chạy cuối
  p50 **0,360 giây**, p95 **1,327 giây**. Không phải SLA khi gọi GPT/Pancake thật.
- Không gửi tin thử đến khách thật; transport ngoài bị chặn/mocked trong tests.

## Đối chiếu bộ cũ

Hai bộ unit/regression cũ có 57 test methods, một số chứa nhiều subtests.
Chạy với engine trích nguyên trạng trước sửa và bản mới đều ghi nhận **41 lỗi
kỳ vọng/subtest, 0 error**; tập test thất bại giống nhau, **không có failure mới**
trong lần đối chiếu. Các kỳ vọng cũ về lời chào, floor giá, marker Demo và dạng câu
trả lời không còn đồng nhất với phiên bản đã tùy chỉnh trước lần nâng cấp này.
Không xóa hoặc làm yếu các assertion để tạo kết quả xanh giả. Toàn bộ bộ cũ chưa
đạt, cần một đợt chuẩn hóa riêng theo chính sách hiện hành.

## Giới hạn và vận hành

- Chỉ phân biệt được bot/nhân viên khi có ID tin gửi do ứng dụng ghi nhận. Tin
  gửi ngoài ứng dụng, cùng danh tính trang và không có provenance được giữ là
  `staff`, không tự khẳng định là bot.
- Đồng bộ tối đa 15.000 tin một lượt; nếu lịch sử chưa đủ hoặc API lặp trang,
  dừng soạn thay vì suy đoán trên dữ liệu thiếu.
- SQLite cần quyền ghi cả thư mục dữ liệu để tạo WAL/SHM. Bản mới không làm lỗi
  toàn bộ hộp thư khi lưu thất bại và chặn AI nếu chưa lưu được trạng thái.
  Không thể sửa quyền Windows vĩnh viễn bằng thay đổi thuật toán.
- Giá báo khác giá kho được chuyển kiểm tra, không tự chấp nhận giá khác.
- Mã đã sửa trên đĩa. Tiến trình cũ cần được khởi động lại để nạp phiên bản mới.

## GitHub

Repository đích: `Truongtv0107/AI_Entropy_chat`.
HEAD cục bộ chuẩn bị cho `codex/stateful-context-20261208`, chưa có commit.
Connector GitHub trả **403 Resource not accessible by integration** khi ghi.
Git CLI bị từ chối tạo `.git/index.lock`. Vì vậy **chưa commit/push được**.
Không đưa `.env`, database, log, tệp token Pancake hoặc dữ liệu khách vào gói mã.
