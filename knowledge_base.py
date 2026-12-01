"""
knowledge_base.py
Seed source for the default KFC Pakistan industry.

Runtime multi-industry KBs live in data/industries.json via services/industries.py
(CRM → Industries / KB). This file still exports KFC constants for seeding + back-compat.
Original SLIC knowledge base is preserved below (commented out) — DO NOT DELETE.
"""

# =============================================================================
# ACTIVE — KFC Pakistan Restaurant Knowledge Base
# =============================================================================

COMPANY_INFO = {
    "name": "KFC Pakistan",
    "short_name": "KFC",
    "tagline": "Finger Lickin' Good",
    "helpline": "111-532-532",
    "website": "kfc.com.pk",
    "apps": "KFC Pakistan App, website kfc.com.pk",
    "hours_en": "Most stores: 11:00 AM to 12:00 AM (midnight). Timings may vary by branch.",
    "hours_ur": "Aksar stores: Subah 11 baje se raat 12 baje tak. Branch ke hisaab se farq ho sakta hai.",
    "payment_channels": "Cash, card, JazzCash, EasyPaisa, in-app payment",
    "delivery": "KFC App, website, and selected delivery partners (where available)",
    "reservations": (
        "Dine-in / table reservations available by phone. "
        "We email a confirmation plus a Google Calendar-style invite, then thank the guest."
    ),
    "currency": "PKR",
}

# Sample menu prices (PKR) for voice orders + invoice — adjust anytime
MENU = {
    "zinger_burger": {"name": "Zinger Burger", "unit_price": 750},
    "mighty_zinger": {"name": "Mighty Zinger", "unit_price": 950},
    "original_recipe_2pc": {"name": "Original Recipe 2pc", "unit_price": 690},
    "hot_wings_5": {"name": "Hot Wings 5pc", "unit_price": 620},
    "bucket_9pc": {"name": "Bucket 9pc", "unit_price": 2890},
    "fries_regular": {"name": "Fries Regular", "unit_price": 320},
    "fries_large": {"name": "Fries Large", "unit_price": 420},
    "drink_regular": {"name": "Soft Drink Regular", "unit_price": 180},
    "drink_large": {"name": "Soft Drink Large", "unit_price": 250},
    "family_deal": {"name": "Family Deal", "unit_price": 3490},
}


def menu_price_list_text() -> str:
    return "\n".join(
        f"- {v['name']}: PKR {v['unit_price']}" for v in MENU.values()
    )

FAQ = {
    "menu_bestsellers": {
        "question_en": "What are your bestsellers / popular items?",
        "question_ur": "Aapke bestsellers ya popular items kaun se hain?",
        "answer_en": (
            "Our popular picks are Zinger Burger, Mighty Zinger, Original Recipe chicken, "
            "buckets for sharing, fries, and soft drinks. Combos usually give better value. "
            "For today's deals, check the KFC app or kfc.com.pk — offers change by city."
        ),
        "answer_ur": (
            "Popular items mein Zinger Burger, Mighty Zinger, Original Recipe chicken, "
            "sharing buckets, fries aur drinks hain. Combos aksar behtar value dete hain. "
            "Aaj ke deals KFC app ya kfc.com.pk par check karein — offers city ke hisaab se change hote hain."
        ),
    },
    "order_howto": {
        "question_en": "How can I place an order?",
        "question_ur": "Order kaise place karoon?",
        "answer_en": (
            "You can order on the KFC Pakistan app or kfc.com.pk for delivery or pickup, "
            "or visit your nearest store. For help with an existing order, share your order ID "
            "or call 111-532-532."
        ),
        "answer_ur": (
            "Aap KFC Pakistan app ya kfc.com.pk se delivery ya pickup order kar sakte hain, "
            "ya nearest store aa jayein. Existing order ke liye order ID share karein "
            "ya 111-532-532 par call karein."
        ),
    },
    "delivery_time": {
        "question_en": "How long does delivery take?",
        "question_ur": "Delivery mein kitna time lagta hai?",
        "answer_en": (
            "Delivery time depends on your area, store load, and weather — often around 30–45 minutes, "
            "but it can vary. The app shows the live ETA after you place the order."
        ),
        "answer_ur": (
            "Delivery time area, store load aur weather par depend karta hai — aksar 30–45 minutes, "
            "lekin farq ho sakta hai. Order ke baad app live ETA dikhati hai."
        ),
    },
    "store_hours": {
        "question_en": "What are your store timings?",
        "question_ur": "Store timings kya hain?",
        "answer_en": (
            "Most KFC stores run from about 11 AM to midnight, but timings can differ by branch. "
            "Tell me your area or branch name and I'll guide you, or check the app for exact hours."
        ),
        "answer_ur": (
            "Aksar KFC stores subah 11 se raat 12 tak khule rehte hain, lekin branch alag ho sakti hai. "
            "Apna area ya branch bata dein, ya exact hours app se check kar lein."
        ),
    },
    "catering_party": {
        "question_en": "Do you do catering or party buckets for events?",
        "question_ur": "Catering ya party buckets events ke liye milte hain?",
        "answer_en": (
            "Yes — we can help with party buckets and group orders. Tell me headcount, date, "
            "and preferred items. For larger events we can also book a short planning meeting "
            "and email you the meeting link plus an invoice summary."
        ),
        "answer_ur": (
            "Ji — party buckets aur group orders available hain. Headcount, date aur preferred items bata dein. "
            "Badi events ke liye short planning meeting bhi book kar sakte hain — meeting link aur invoice "
            "email par bhej denge."
        ),
    },
    "complaint_refund": {
        "question_en": "I have a complaint about my order / want a refund.",
        "question_ur": "Mera order ka complaint hai / refund chahiye.",
        "answer_en": (
            "I'm sorry about that — that's frustrating. Please share your order ID and what went wrong. "
            "I can note it and, if needed, connect you to a human team member right away."
        ),
        "answer_ur": (
            "Maaf kijiye — yeh bilkul frustrating hai. Order ID aur masla bata dein. "
            "Main note kar leti hoon, aur zarurat ho toh abhi human team se connect kar deti hoon."
        ),
    },
    "halal": {
        "question_en": "Is KFC Pakistan halal?",
        "question_ur": "Kya KFC Pakistan halal hai?",
        "answer_en": (
            "KFC Pakistan follows local food safety and sourcing standards for the market. "
            "For the latest official statement, please check kfc.com.pk or ask your nearest store manager."
        ),
        "answer_ur": (
            "KFC Pakistan local food safety aur sourcing standards follow karta hai. "
            "Latest official info ke liye kfc.com.pk check karein ya nearest store manager se poochhein."
        ),
    },
    "loyalty_deals": {
        "question_en": "How do I get deals and offers?",
        "question_ur": "Deals aur offers kaise milengi?",
        "answer_en": (
            "Best place is the KFC Pakistan app — deals and coupons show there by city. "
            "Website banners also list current promotions."
        ),
        "answer_ur": (
            "Sab se behtar KFC Pakistan app hai — deals city ke hisaab se wahan dikhti hain. "
            "Website par bhi current promotions milte hain."
        ),
    },
    "locations": {
        "question_en": "Where is the nearest KFC?",
        "question_ur": "Nearest KFC kahan hai?",
        "answer_en": (
            "Tell me your city and area — I'll help you find a nearby store. "
            "You can also use store locator on kfc.com.pk or in the app."
        ),
        "answer_ur": (
            "Apna city aur area bata dein — nearest store guide kar dungi. "
            "Store locator kfc.com.pk ya app mein bhi hai."
        ),
    },
    "book_meeting": {
        "question_en": "Can I book a meeting for catering / corporate order?",
        "question_ur": "Catering ya corporate order ke liye meeting book kar sakta hoon?",
        "answer_en": (
            "Absolutely. Share your name, email, preferred date/time, and roughly how many people. "
            "I'll book it, send a Zoom/Google Meet link to your email, and email an invoice-style summary."
        ),
        "answer_ur": (
            "Bilkul. Apna naam, email, preferred date/time aur takreeban kitne log — yeh bata dein. "
            "Main book kar ke Zoom/Google Meet link email par bhejungi, saath invoice-style summary bhi."
        ),
    },
    "book_reservation": {
        "question_en": "Can I book a table / make a reservation?",
        "question_ur": "Kya main table reserve / reservation book kar sakta hoon?",
        "answer_en": (
            "Yes — you can book a dine-in reservation with us. I'll need your name, email, "
            "preferred date and time, party size (how many people), and optionally which branch or city. "
            "Once booked, we'll email you a reservation confirmation and a Google Calendar-style invite "
            "so you can add it to your calendar. Then I'll thank you for choosing KFC — "
            "we're glad to have you!"
        ),
        "answer_ur": (
            "Ji — aap dine-in reservation book kar sakte hain. Naam, email, preferred date/time, "
            "kitne log, aur optionally branch/city bata dein. Book hone ke baad confirmation email "
            "aur Google Calendar-style invite bhejenge. Phir shukriya — KFC choose karne ka dil se thanks!"
        ),
    },
    "reservation_confirm_thanks": {
        "question_en": "What happens after my reservation is booked?",
        "question_ur": "Reservation book hone ke baad kya hota hai?",
        "answer_en": (
            "After your reservation is confirmed: (1) you get an email confirmation with the details, "
            "(2) you get a Google Calendar-style email/invite so you can save the date, and "
            "(3) we thank you warmly — thanks for having us / thanks for choosing KFC, "
            "we look forward to serving you!"
        ),
        "answer_ur": (
            "Reservation confirm hone ke baad: (1) details wali confirmation email, "
            "(2) Google Calendar-style invite taake date save ho, "
            "(3) warm thanks — KFC choose karne ka shukriya, aapka intezaar rahega!"
        ),
    },
}

# What Ayesha should collect before confirming a reservation (SMTP wired later)
RESERVATION_FIELDS = [
    "customer_name",
    "customer_email",
    "date_time",
    "party_size",
    "branch_or_city",  # optional but preferred
    "notes",  # optional special requests
]

RESERVATION_THANKS_EN = (
    "Perfect — your reservation is booked! We've emailed your confirmation and a "
    "Google Calendar-style invite. Thanks so much for choosing KFC — we're really "
    "glad to have you, and we look forward to seeing you!"
)

# How Ayesha should confirm emails on a live call (real-world phone etiquette)
EMAIL_CONFIRM_SCRIPT_EN = (
    "Ask for the email, then repeat it back with spelling "
    "(e.g. 'J-O-H-N at gmail dot com — john@gmail.com, is that right?'). "
    "If unclear, ask them to spell letter by letter. "
    "If they correct you, repeat the corrected version once. "
    "Only send the confirmation / calendar invite after they say yes."
)

RESERVATION_THANKS_UR = (
    "Perfect — aapki reservation book ho gayi! Confirmation aur Google Calendar-style "
    "invite email par bhej diya hai. KFC choose karne ka dil se shukriya — aapka intezaar rahega!"
)

INBOUND_GREETING_EN = (
    "Hey! Thanks so much for calling KFC — this is Ayesha. "
    "Quick question — would you like to place a food order, or reserve a table today?"
)

INBOUND_GREETING_UR = (
    "Assalam-o-Alaikum! KFC mein khush amdeed. Main Ayesha bol rahi hoon. "
    "Bataiye — order, deal, store, ya catering?"
)

OUTBOUND_GREETING_UR = (
    "Assalam-o-Alaikum! Main Ayesha hoon, KFC se. "
    "Bas ek short baat thi — free hain ek minute?"
)

OUTBOUND_GREETING_EN = (
    "Hi there! This is Ayesha calling from KFC. "
    "Hope you're having a good day — is now an okay time for a quick chat?"
)

TRANSFER_MESSAGE_EN = (
    "Of course — I totally get that. Let me get a teammate who can help you better. One moment."
)

TRANSFER_MESSAGE_UR = (
    "Ji zaroor — main aapko abhi apni team se connect karti hoon. Bas ek second."
)

DECLINED_MESSAGE_EN = (
    "No worries at all — I completely understand. Thanks so much for your time. Take care!"
)

DECLINED_MESSAGE_UR = (
    "Koi baat nahi — aapka time dene ka shukriya. Khuda Hafiz!"
)


# =============================================================================
# ORIGINAL SLIC KNOWLEDGE BASE (PRESERVED — COMMENTED OUT)
# Do not delete. Uncomment to restore State Life Insurance agent content.
# =============================================================================
#
# COMPANY_INFO = {
#     "name": "State Life Insurance Corporation of Pakistan",
#     "short_name": "SLIC / State Life",
#     "tagline": "Your Life, Our Responsibility.",
#     "helpline": "051-111-777-542",
#     "website": "statelife.com.pk",
#     "principal_office": "State Life Building No. 9, Dr. Ziauddin Ahmed Road, Karachi-75530",
#     "pabx": "021-99202800",
#     "hours_en": "Monday to Friday, 9:00 AM to 5:00 PM",
#     "hours_ur": "Peer se Juma: Subah 9 baje se Shaam 5 baje tak",
#     "apps": "MyState mobile app, E-pay on statelife.com.pk",
#     "payment_channels": "MyState app, E-pay, JazzCash, QuickPay, Alfa App, Sohni Dharti",
# }
#
# FAQ = { ... SLIC FAQs preserved in git history / previous version ... }
#
# INBOUND_GREETING_EN / INBOUND_GREETING_UR / OUTBOUND_GREETING_UR
# TRANSFER_MESSAGE_EN / TRANSFER_MESSAGE_UR  — original SLIC strings
# =============================================================================
