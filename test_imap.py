import imaplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime

imap = imaplib.IMAP4_SSL("mail.kanastacaravanpark.com.au", 993)
imap.login("sales@kanastacaravanpark.com.au", "Surfthat78922@")
imap.select("INBOX.AI DRAFTS")

msg = MIMEMultipart()
msg["From"] = "sales@kanastacaravanpark.com.au"
msg["To"] = "test@example.com"
msg["Subject"] = "Re: Test Booking Enquiry"
msg["Date"] = datetime.now().strftime("%a, %d %b %Y %H:%M:%S +0000")
body = "Hi Sarah,\n\nThanks for your enquiry! We have pet-friendly options available.\n\nThe Kanasta Team"
msg.attach(MIMEText(body, "plain"))

result = imap.append("INBOX.AI DRAFTS", r"\Draft", None, msg.as_bytes())
print("Append result:", result[0])
imap.logout()
print("Done - check INBOX.AI DRAFTS in your webmail")
