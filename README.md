# Entropy AI Chatbot

## Bản đang triển khai

Entry point hiện tại là `AI_chat_Entropy.py`. Hai module `conversation_store.py`
và `conversation_context.py` bổ sung lưu trữ và quản lý trạng thái; giữ cả ba tệp
cùng thư mục khi chạy hoặc sao chép sang máy khác.

```powershell
python -m pip install openpyxl
python AI_chat_Entropy.py
```

Ứng dụng mở ở `http://127.0.0.1:8767`. `.env` và `data/` chứa cấu hình, khóa và
dữ liệu cục bộ, không nằm trong Git. Kết nối Pancake dùng tệp API XLSX riêng qua
`ENTROPY_PANCAKE_WORKBOOK`; không đưa tệp có token vào repository. Nếu chưa có
Pancake hoặc dữ liệu huấn luyện cũ, có thể dùng phần Demo với kho đã cấu hình.

- Bộ nhớ riêng theo conversation_id; actor khách, nhân viên, bot được giữ riêng.
- Theo dõi sản phẩm, các máy đang so sánh, giá báo theo SKU và trạng thái hội thoại.
- Lưu raw khi đồng bộ; phân tích và tóm tắt khi cần trả lời.
- Đồng bộ phần lịch sử bị thiếu trước khi tạo nháp; bản nháp có version và được
  kiểm tra lại trước khi gửi. Tồn kho/giá/cấu hình được đọc từ kho hiện tại.
- Schema SQLite được bổ sung theo migration, không xóa bảng hoặc lịch sử cũ.
- Lỗi log chỉ chứa loại lỗi và mã SQLite, không in nội dung khách hoặc URL có khóa.

Kế hoạch và phân tích: [docs/STATEFUL_CONTEXT.md](docs/STATEFUL_CONTEXT.md).
Kết quả và giới hạn kiểm thử: [docs/STATEFUL_TEST_REPORT.md](docs/STATEFUL_TEST_REPORT.md).

```powershell
python -m unittest discover -s tests -p test_conversation_store.py -v
python -m unittest discover -s tests -p test_conversation_context.py -v
python -m unittest discover -s tests -p test_stateful_integration.py -v
```

Các bài kiểm thử cũ được giữ lại trong `test_app.py` và `test_regressions.py`.
Chúng kiểm tra engine nhúng độc lập, trong khi integration test kiểm tra đúng entry
point đang chạy. Một số kỳ vọng cũ khác với chính sách hiện tại; xem báo cáo thay
vì coi toàn bộ bộ kiểm thử cũ là đã đạt.

## Tài liệu phiên bản trước

Phần dưới là hướng dẫn engine RAG/CLI trước khi gộp ứng dụng. Những chỗ đề cập
`app.py` hoặc launcher cũ không phải entry point hiện tại.

# Chatbot RAG tư vấn laptop qua Pancake và OpenAI API

Bản đầu tiên cho Pancake Inbox: webhook → hàng đợi SQLite → truy xuất vector catalogue/chính sách → mô hình Ollama → kiểm tra nguồn → trả lời qua Pancake. Không cần có người trực để trả lời các ca bot xử lý được. Ca thiếu dữ liệu được lưu trong danh sách công việc để nhân viên xem khi có mặt.

## Cấu trúc thư mục

```text
CHATBOT_CTY/
├── app.py                 # Ứng dụng và CLI chính
├── run_chatbot.pyw        # Trình chạy Python không hiện terminal
├── knowledge/             # Danh mục, FAQ và chính sách cho RAG
├── data/                  # SQLite và dữ liệu vận hành cục bộ (không commit)
├── tests/                 # Kiểm thử tự động
├── docs/                  # Hướng dẫn vận hành bổ sung
├── launchers/             # Mã nguồn và file chạy launcher Windows
├── logs/                  # Log lúc chạy (không commit)
├── .env.example           # Mẫu cấu hình, không chứa khóa thật
└── README.md
```

Giữ `app.py`, `.env`, `knowledge/` và `data/` ở các vị trí trên vì ứng dụng đang dùng đường dẫn tương đối từ thư mục gốc dự án.

Hướng dẫn ngắn nằm trong [`docs/CHAY_OPENAI.txt`](docs/CHAY_OPENAI.txt) và [`docs/HUONG_DAN_CAP_NHAT.txt`](docs/HUONG_DAN_CAP_NHAT.txt).

**Trạng thái bàn giao:** đã viết mã và kiểm thử bằng mô phỏng API. Chưa kết nối tài khoản Pancake, chưa tải/chạy mô hình Ollama và chưa kiểm thử trên tin nhắn thật. Không phải hệ thống đã được bật trên trang của bạn.

## 1. Chuẩn bị và chạy

Cần Python 3.11 trở lên, OpenAI API key và đường HTTPS công khai trỏ về dịch vụ. Phần Python dùng thư viện chuẩn, không cần pip install. Máy chủ phải chạy liên tục nếu cần bot hoạt động cả ngày.

Trong thư mục đã giải nén, chạy bằng PowerShell:

```powershell
Copy-Item .env.example .env
python app.py secret
# Dán chuỗi vừa tạo vào APP_SECRET trong file .env.
python app.py index
python app.py serve
```

Tạo khóa tại https://platform.openai.com/api-keys và đặt vào `OPENAI_API_KEY` trong `.env` trên máy chủ. Không gửi khóa qua tin nhắn, không đưa `.env` lên Git. Mặc định dùng `gpt-4o-mini` và `text-embedding-3-small`. Đổi mô hình embedding hoặc nội dung kiến thức thì chạy lại lệnh index. Ngưỡng MIN_SCORE phải hiệu chỉnh bằng câu hỏi thật; giá trị mặc định không phải xác suất trả lời đúng.

Muốn quay lại Ollama cục bộ: đặt `AI_PROVIDER=ollama`, `EMBED_MODEL=embeddinggemma`, `CHAT_MODEL=qwen3:4b` và bảo đảm Ollama đang chạy.

## 2. Nạp dữ liệu cửa hàng

- Sửa `knowledge/products.csv`: SKU, tên máy, CPU, RAM, SSD, GPU, giá VNĐ, tồn kho, nhu cầu phù hợp, ghi chú và thời điểm cập nhật ISO 8601 có múi giờ. Ví dụ `2026-11-07T14:00:00+07:00`.
- Sửa các file `.md` trong `knowledge/policies/` bằng chính sách được duyệt. Mỗi đoạn phải chứa đủ điều kiện áp dụng; đừng tách ngoại lệ ra khỏi cam kết.
- Dữ liệu kèm theo chỉ là mẫu, không phải báo giá thật. Phải thay mẫu và kiểm tra trước khi đặt DATA_APPROVED=true.
- Bot đọc giá và tồn kho trực tiếp từ CSV ở mỗi lần trả lời, không lấy số liệu do mô hình sinh. Máy hết hàng, vượt ngân sách được nhận diện hoặc có dữ liệu quá cũ sẽ bị loại. Mặc định thời hạn là 24 giờ, chỉnh PRODUCT_MAX_AGE_HOURS nếu cần chặt hơn.
- Bản này **chưa đồng bộ Pancake POS**, chưa đọc trực tiếp XLSX/PDF, chưa tự kiểm tra hiệu năng game. Xuất Excel ra CSV UTF-8 theo mẫu trước. Không dùng mốc thời gian giả để vượt kiểm tra dữ liệu cũ.

## 3. Kết nối Pancake

1. Chọn đúng trang trong Pancake; lấy Page ID và Page Access Token tại phần công cụ/cài đặt trang theo tài liệu Pancake.
2. Điền PANCAKE_PAGE_ID và PANCAKE_PAGE_TOKEN trong `.env` ở máy chủ. Không gửi token trong chat hoặc đưa lên Git.
3. Đưa dịch vụ sau reverse proxy HTTPS, ví dụ địa chỉ webhook:
   `https://ten-mien-cua-ban/webhooks/pancake?key=APP_SECRET_CUA_BAN`
   Đây là khóa do ứng dụng này tự kiểm tra, không phải chữ ký webhook do Pancake cung cấp. Tắt log query string ở reverse proxy. Chỉ mở các đường cần thiết, bảo vệ riêng các đường /admin.
4. Cấu hình URL webhook trong phần công cụ của trang Pancake. Kiểm tra quyền admin, quyền API và hạn mức kết nối webhook của gói đang dùng. Chỉ đăng ký sự kiện cần thiết: messaging và conversation.
5. Giữ AUTO_SEND=false để thử một hội thoại của chính cửa hàng. Xem các câu nháp tại API `/admin/jobs`.
6. Khi đã duyệt dữ liệu và kiểm thử trên trang: đặt DATA_APPROVED=true, AUTO_SEND=true rồi khởi động lại. Khi đó bot **thực sự gửi tin cho khách**.

Mã hiện hỗ trợ tin nhắn văn bản INBOX của một trang. Bình luận, ảnh, giọng nói và hội thoại nhiều khách chưa được tư vấn tự động. Không tự gửi lời mời, tin tiếp thị hoặc tin chủ động ngoài luồng khách hỏi. Kênh cụ thể cần kiểm thử vì quy định gửi tin khác nhau.

## 4. Nhân viên tiếp quản và không có người trực

- Khách yêu cầu người thật, hỏi khiếu nại/hoàn tiền hoặc thiếu dữ liệu: lưu công việc có trạng thái `handoff_sent` (khi bật gửi thật); trả lời rằng nhân viên sẽ kiểm tra khi có mặt. Không hứa đang có người online.
- Danh sách này nằm trong ứng dụng, **chưa tự gán nhân viên hoặc tạo thông báo trong giao diện Pancake**. Cần theo dõi `/admin/jobs` hoặc bổ sung cảnh báo sau.
- Tạo nhãn tiếp quản trong Pancake, lấy ID nhãn vào HUMAN_TAG_IDS. Sự kiện có nhãn sẽ dừng bot cho hội thoại. Có thể dừng/chạy lại bằng `/admin/pause`. Bỏ nhãn không tự chạy lại, cần dùng API resume rõ ràng.
- Tin do trang gửi không kích hoạt bot. **Không tự suy luận nhân viên đã tiếp quản chỉ từ tin gửi của trang**, vì tin bot và nhân viên có thể cùng danh tính trang. Nhân viên phải gắn nhãn hoặc pause trước khi trả lời để tránh tranh lời.
- Lỗi mô hình sẽ tạo thông báo ghi nhận thay vì tự đoán. Lỗi gửi API được lưu `review`, không tự gửi lại vì có thể tin đã được nhận nhưng kết nối bị mất. Kiểm tra hội thoại trước khi xử lý lại.

## 5. Kiểm tra API cục bộ

```powershell
$headers = @{ 'X-App-Key' = 'KHOA_APP_SECRET' }
$body = @{ message = 'Tư vấn laptop văn phòng ngân sách 15 triệu' } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8787/admin/chat -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
Invoke-RestMethod http://127.0.0.1:8787/admin/jobs -Headers $headers
$pause = @{ conversation_id = 'ID_HOI_THOAI'; paused = $true } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8787/admin/pause -Method Post -Headers $headers -ContentType 'application/json' -Body $pause
python -m unittest discover -s tests -v
```

`/admin/chat` thử một lượt, không gửi Pancake và không giữ lịch sử. Hội thoại nhận qua webhook giữ 12 lượt gần nhất. `/health` chỉ kiểm tra tiến trình HTTP, không xác nhận Ollama hoạt động.

## 6. Giới hạn cần biết khi chạy thật

- RAG dùng embedding + cosine; mô hình lập kế hoạch từ các đoạn truy xuất. Trình kết xuất chỉ dùng SKU có nguồn và trích chính sách có kiểm tra; giá/cấu hình lấy từ CSV. Điều này giảm thông tin bịa, nhưng vẫn phải đánh giá chất lượng chọn máy và đoạn chính sách với dữ liệu thật.
- Nhận diện ngân sách hiện có các mẫu như “dưới 15 triệu”, “ngân sách 15 triệu”; chưa bao phủ mọi cách viết hoặc khoảng giá. Nên bổ sung chuẩn hóa ngân sách trước khi triển khai rộng.
- SQLite và một worker phù hợp bản đầu tiên, **chưa phải kiến trúc chịu tải lớn**. Một lần gọi mô hình có thể chờ tối đa 120 giây; khách đông có thể xếp hàng. Nếu nhiều khách đồng thời cần worker/queue ngoài và khóa theo hội thoại.
- Có chống trùng theo ID tin nhắn và lưu hàng đợi trước khi trả webhook 200. Khi khởi động lại, công việc đang xử lý chuyển review để tránh gửi trùng. Chưa có bảo đảm exactly-once từ API phía ngoài.
- Dữ liệu hội thoại lưu trong SQLite chưa mã hóa. Đặt quyền truy cập, lịch lưu/xóa và sao lưu phù hợp. Chưa có màn hình quản trị hoặc đăng nhập nhiều tài khoản.
- Chưa triển khai HTTPS, giám sát 24/7 hay đồng bộ giá/tồn tự động. Cần máy chủ và cấu hình tài khoản để hoàn tất vận hành.

## 7. Tạo dữ liệu từ hội thoại đơn đã giao

Thêm `PANCAKE_POS_SHOP_ID` và `PANCAKE_POS_API_KEY` vào `.env`. Script mặc định lấy đơn Pancake POS có trạng thái `3` (`Đã nhận`), đọc hội thoại gắn với đơn và xuất các cặp hỏi–đáp ẩn danh:

```powershell
python scripts/export_pancake_training.py
```

Kết quả mặc định nằm tại `data/training/pancake_delivered.jsonl`. Script không xuất ID đơn/khách và tự che số điện thoại, email, liên kết cùng các dòng tên/địa chỉ nhận hàng. Mọi mẫu được đánh dấu `reviewed=false`; phải đọc, loại nội dung sai hoặc riêng tư còn sót và duyệt thủ công trước khi dùng. Tùy chọn cũ `--delivered-tag` vẫn dùng được nếu muốn xuất theo nhãn hội thoại từ Page API.

Đây là dữ liệu ứng viên, chưa tự động trở thành kiến thức của chatbot. Với FAQ và chính sách, nên tổng hợp câu trả lời đã duyệt vào `knowledge/faq/` hoặc `knowledge/policies/`; chỉ fine-tune khi đã có tập dữ liệu đủ sạch và mục tiêu đánh giá rõ ràng.

Khi file `data/training/pancake_delivered.jsonl` tồn tại, lệnh `python app.py index` sẽ đưa các cặp hỏi–đáp vào chỉ mục RAG với loại `training`. Chatbot chỉ dùng câu trả lời lịch sử khi độ tương đồng đạt `TRAINING_MIN_SCORE` (mặc định `0.82`); các luồng giá, tồn kho, tư vấn sản phẩm, chính sách và chốt đơn vẫn ưu tiên dữ liệu có cấu trúc hiện tại.

### Cache đơn Pancake POS

Đơn đã chốt tải từ Pancake được lưu tại `data/cache/pancake_confirmed_orders.json`. Các lần đọc/xuất sau dùng cache và không gọi lại API:

```powershell
python scripts/export_pancake_confirmed_orders.py
```

Chỉ đồng bộ lại khi cần dữ liệu mới:

```powershell
python scripts/export_pancake_confirmed_orders.py --refresh
```

Thư mục `data/` không được commit vì cache chứa thông tin khách hàng.

## Tài liệu đối chiếu

- Pancake REST: https://developer.pancake.biz/openapi/openapi.yaml
- Pancake webhook: https://developer.pancake.biz/openapi/webhook.yaml
- OpenAI quickstart: https://developers.openai.com/api/docs/quickstart
- OpenAI embeddings: https://developers.openai.com/api/docs/guides/embeddings
- OpenAI Structured Outputs: https://developers.openai.com/api/docs/guides/structured-outputs

Đã đối chiếu payload messaging, InboxMessage (action=reply_inbox, message) và kiểm tra `success` ở phản hồi gửi tin. Không dùng token người dùng để thay Page Access Token.
