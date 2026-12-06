-- Two demo businesses of different types, to show one system serving many businesses.
-- Dial 100 or 200 from the test softphone.

INSERT INTO businesses (id, name, plan, max_concurrent_calls) VALUES
    ('11111111-1111-1111-1111-111111111111', 'Sri Murugan Services', 'pilot', 2),
    ('22222222-2222-2222-2222-222222222222', 'Thendral Restaurant',  'pilot', 2);

-- transfer_number 1002 = the staff softphone created by setup.sh (a real mobile number from week 3).
INSERT INTO agents (id, business_id, name, greeting, instructions, transfer_number, ivr) VALUES
(
    'aaaaaaaa-1111-1111-1111-111111111111',
    '11111111-1111-1111-1111-111111111111',
    'Receptionist',
    'வணக்கம்! ஸ்ரீ முருகன் சர்வீசஸ்-க்கு அழைத்ததற்கு நன்றி. நான் உங்களுக்கு எப்படி உதவ முடியும்?',
    $$You answer calls for Sri Murugan Services (ஸ்ரீ முருகன் சர்வீசஸ்), a home appliance and AC service business in T. Nagar, Chennai.
Facts, already in spoken Tamil (say them with these words):
- நேரம்: திங்கள் முதல் சனி வரை, காலை 9 மணி முதல் இரவு 8 மணி வரை திறந்திருக்கும். ஞாயிறு விடுமுறை.
- முகவரி: 12, காந்தி ரோடு, தி. நகர், சென்னை.
- சேவைகள்: AC service மற்றும் repair, washing machine, fridge repair, electrical வேலைகள்.
- AC service visit charge 499 ரூபாய். Repair estimate இலவசம்.
- Technician visit ஒரு மணி நேர slot-ஆக book செய்யலாம்: திங்கள் முதல் சனி வரை, காலை 10 மணி முதல் மாலை 6 மணி வரை.
- For complaints or price negotiation, transfer the caller to the owner.$$,
    '1002',
    $${
      "menu": "வணக்கம்! ஸ்ரீ முருகன் சர்வீசஸ்-க்கு அழைத்ததற்கு நன்றி. Technician booking-க்கு 1 அழுத்தவும். உரிமையாளரிடம் பேச 2 அழுத்தவும். அல்லது உங்களுக்கு என்ன வேண்டும் என்று சொல்லுங்கள்.",
      "options": {
        "1": {"say": "சரி. எந்த நாள், எந்த நேரத்துக்கு technician வரணும்?",
              "note": "The caller pressed 1: they want to book a technician visit."},
        "2": {"say": "ஒரு நிமிடம், உரிமையாளரிடம் இணைக்கிறேன்.", "transfer": "1002"}
      }
    }$$::jsonb
),
(
    'aaaaaaaa-2222-2222-2222-222222222222',
    '22222222-2222-2222-2222-222222222222',
    'Receptionist',
    'வணக்கம்! தென்றல் உணவகத்துக்கு அழைத்ததற்கு நன்றி. நான் உங்களுக்கு எப்படி உதவ முடியும்?',
    $$You answer calls for Thendral Restaurant (தென்றல் உணவகம்), a South Indian vegetarian restaurant in Anna Nagar, Chennai.
Facts, already in spoken Tamil (say them with these words):
- நேரம்: தினமும் காலை 7 மணி முதல் இரவு 10:30 மணி வரை திறந்திருக்கும்.
- முகவரி: 45, 2-வது அவென்யூ, அண்ணா நகர், சென்னை.
- மதிய சாப்பாடு (meals) மதியம் 12 மணி முதல் 3:30 மணி வரை, 180 ரூபாய். டிபன் நாள் முழுவதும் கிடைக்கும்.
- 5 கிலோமீட்டருக்குள் parcel மற்றும் home delivery உண்டு.
- Table booking: மதியம் 12 மணி முதல் 3:30 மணி வரை, இரவு 7 மணி முதல் 10:30 மணி வரை.
- Party orders for 20 or more people need one day notice: take a message for these.$$,
    '1002',
    NULL
);

INSERT INTO resources (business_id, name, slot_minutes, capacity, hours) VALUES
(
    '11111111-1111-1111-1111-111111111111', 'Technician visit', 60, 2,
    '{"mon": [["10:00","18:00"]], "tue": [["10:00","18:00"]], "wed": [["10:00","18:00"]],
      "thu": [["10:00","18:00"]], "fri": [["10:00","18:00"]], "sat": [["10:00","18:00"]], "sun": []}'
),
(
    '22222222-2222-2222-2222-222222222222', 'Table', 90, 8,
    '{"mon": [["12:00","15:30"],["19:00","22:30"]], "tue": [["12:00","15:30"],["19:00","22:30"]],
      "wed": [["12:00","15:30"],["19:00","22:30"]], "thu": [["12:00","15:30"],["19:00","22:30"]],
      "fri": [["12:00","15:30"],["19:00","22:30"]], "sat": [["12:00","15:30"],["19:00","22:30"]],
      "sun": [["12:00","15:30"],["19:00","22:30"]]}'
);

INSERT INTO phone_numbers (number, business_id, agent_id) VALUES
    ('100', '11111111-1111-1111-1111-111111111111', 'aaaaaaaa-1111-1111-1111-111111111111'),
    ('200', '22222222-2222-2222-2222-222222222222', 'aaaaaaaa-2222-2222-2222-222222222222');
