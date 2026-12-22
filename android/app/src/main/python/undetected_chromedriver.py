"""Lớp đệm thay undetected-chromedriver trên Android.
Thư viện nạp gói này ở đầu chrome_driver.py. Trên Android không có Chrome,
và cũng không cần: đăng nhập do app đảm nhận. Chỉ cần nạp được."""
class ChromeOptions:
    def add_argument(self, *a, **k): pass

def Chrome(*a, **k):
    raise RuntimeError("Trên Android, đăng nhập do app thực hiện.")
