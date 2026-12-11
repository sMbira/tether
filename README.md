# Tether — Veterinary Care Platform & Backend API

Tether connects pet owners with veterinary professionals for online appointment scheduling, a searchable veterinary directory with ratings and reviews, telemedicine consultations, home visits, educational pet-care resources, and 24/7 emergency triage support.

---

## Project Architecture

The repository pairs the original static frontend (`index.html`, `services.html`, `about.html`, `contact.html`, `styles.css`, `images/`) with a modular **Python / Flask** REST API and **SQLite** database:

```text
tether/
├── app.py                   # Entrypoint (local dev & WSGI for Gunicorn)
├── requirements.txt         # Python dependencies
├── .env.example             # Environment variable template
├── backend/
│   ├── __init__.py          # Flask app factory, CORS, error handlers, static asset serving
│   ├── config.py            # Environment-driven configuration
│   ├── database.py          # SQLite schema, connection management, realistic seed data
│   ├── auth_utils.py        # Werkzeug password hashing & signed Bearer tokens
│   ├── validators.py        # Shared payload parsing & input validation
│   └── routes/
│       ├── meta.py          # /api/health, /api/services
│       ├── auth.py          # /api/auth/register, /api/auth/login, /api/auth/me
│       ├── pets.py          # /api/pets (CRUD for pet profiles)
│       ├── vets.py          # /api/vets (directory search, profiles, reviews & ratings)
│       ├── appointments.py  # /api/appointments (in-clinic, telemedicine, home visits)
│       ├── resources.py     # /api/resources (educational articles & guides)
│       ├── emergencies.py   # /api/emergencies (24/7 triage & auto-dispatch)
│       └── contact.py       # /api/contact (Contact Us form submissions & admin triage)
├── tests/
│   └── test_api.py          # Automated end-to-end API test suite
├── index.html
├── services.html            # All 6 service cards wired with live counts
├── vets.html                # Interactive veterinary directory, filters & reviews
├── appointments.html        # In-clinic, telemedicine & home visit booking + lookup
├── resources.html           # Searchable pet health library & article reader
├── emergency.html           # 24/7 emergency triage & ticket tracker
├── account.html             # Customer account hub (pets, bookings, receipts)
├── admin.html               # Role-based operations dashboard (admin, staff, suppliers)
├── records.html             # Registered customer's Pet Medical Records Book
├── customer-login.html      # Dedicated Customer login & registration portal
├── admin-login.html         # Dedicated Administrator login portal
├── staff-login.html         # Dedicated Clinic Staff login portal
├── supplier-login.html      # Dedicated Medical Supplier login portal
├── about.html
├── contact.html             # Wired to POST /api/contact
├── tether-app.js            # Shared frontend API & auth helper
├── styles.css
└── images/
```

---

## Quickstart

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure Environment (Optional)
Copy `.env.example` to `.env` and customize `SECRET_KEY`, `DATABASE_PATH`, or `PORT` if desired. By default, the app creates and seeds `instance/tether.db` automatically on first launch.

### 3. Run Locally
```bash
python app.py
```
Then open `http://127.0.0.1:5000` in your browser. Flask serves both the frontend pages and the `/api/*` endpoints from the same origin.

### Production (Gunicorn)
```bash
gunicorn -w 4 -b 0.0.0.0:5000 app:app
```

---

## Seeded Data & Default Accounts

When `AUTO_SEED=true` (the default), the database is seeded on first startup with:
- **5 veterinarians** across General Practice, 24/7 Emergency & Critical Care, Home Visits, Exotic Pets, and Emergency Surgery, complete with initial reviews and ratings.
- **4 educational articles** covering vaccinations, telemedicine prep, emergency warning signs, and senior pet care.
- **5 veterinary medical supply SKUs** and **2 sample restock orders**.
- **3 demo dashboard accounts** (change passwords in production):
  - **Pet Owner (with sample Records Book):** `owner@tether.vet` / `TetherOwner123!`
  - **Admin:** `admin@tether.vet` / `TetherAdmin123!`
  - **Clinic Staff:** `staff@tether.vet` / `TetherStaff123!`
  - **Medical Supplier:** `supplier@tether.vet` / `TetherSupply123!`

---

## REST API Reference

Authentication uses signed Bearer tokens returned from `/api/auth/register` or `/api/auth/login`:
```http
Authorization: Bearer <token>
```

### Platform & Services
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Health check & database connectivity |
| `GET` | `/api/services` | Public | Live summary of Tether's 6 core services |

### Authentication & Pets
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/api/auth/register` | Public | Register a `pet_owner` or `vet` account |
| `POST` | `/api/auth/login` | Public | Login and receive a signed Bearer token |
| `GET` | `/api/auth/me` | User | Get current user profile |
| `GET` | `/api/pets` | User | List the user's saved pets |
| `POST` | `/api/pets` | User | Create a pet profile |
| `GET` / `PUT` / `PATCH` / `DELETE` | `/api/pets/<id>` | Owner / Admin | View, update, or delete a pet profile |

### Veterinary Directory & Reviews
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/vets` | Public | Search/filter vets (`q`, `specialty`, `location`, `telemedicine`, `home_visits`, `emergency`, `min_rating`) |
| `GET` | `/api/vets/<id>` | Public | Get veterinarian details with reviews |
| `POST` | `/api/vets` | Vet / Admin | Add a veterinarian to the directory |
| `GET` | `/api/vets/<id>/reviews` | Public | List reviews and average rating for a vet |
| `POST` | `/api/vets/<id>/reviews` | Public / User | Submit a 1–5 star rating and review (auto-updates average) |

### Appointments, Booking Fees & Downloadable Receipts
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/appointments/fee-quote?vet_id=<id>` | Public | Get booking fee (`$15.00`) + vet consultation fee breakdown |
| `POST` | `/api/appointments` | **User (Sign-In Required)** | Book `in_clinic`, `telemedicine`, or `home_visit`; charges booking fee and issues `RCP-BK-XXXXXX` booking receipt |
| `POST` | `/api/appointments/<id>/pay-full` | Owner / Staff / Admin | Pay remaining consultation balance and issue `RCP-FL-XXXXXX` full payment receipt |
| `GET` | `/api/appointments/<id>/receipt/booking` | Owner / Staff / Admin | Download separate **Booking Fee Receipt** (`?format=html|txt|json`) |
| `GET` | `/api/appointments/<id>/receipt/full` | Owner / Staff / Admin | Download separate **Full Payment Receipt** once balance is paid (`?format=html|txt|json`) |
| `GET` | `/api/appointments` | User / Staff / Admin | List bookings (scoped to user, or all for staff/admin) |
| `PATCH` / `DELETE` | `/api/appointments/<id>` | Owner / Staff / Admin | Reschedule, update status, or cancel an appointment |

### Customer Pet Medical Records Book (`/api/records`)
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/records` | Registered User / Staff / Admin | View pet medical history (interventions, ailments, pet age, vaccines given, next vaccine schedule, doctor, date/time) |
| `GET` | `/api/records/book/download` | Registered User / Staff / Admin | Download printable HTML **Pet Medical Records Book** |
| `POST` / `PATCH` | `/api/records` | Vet / Staff / Admin | Log or update a clinical intervention in a customer's records book |
| `GET` | `/api/dashboard/records-summary` | Admin / Staff | Summarized clinical view: KPIs, top ailments, doctor activity, and condensed per-pet summary |

### Admin, Staff & Medical Supplier Dashboard (`/api/dashboard`)
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/dashboard/overview` | Admin / Staff / Supplier | Role-scoped KPI metrics (revenue, bookings, emergencies, inventory, orders) |
| `GET` / `POST` / `PATCH` | `/api/dashboard/users` | Admin | View, create, and update user roles (`admin`, `staff`, `medical_supplier`, `vet`, `pet_owner`) |
| `GET` | `/api/dashboard/payments` | Admin / Staff | View booking fee and full payment ledger |
| `GET` / `POST` / `PATCH` / `DELETE` | `/api/dashboard/supplies` | Admin / Supplier (read: Staff) | Manage veterinary medical supplies catalog & stock levels |
| `GET` / `POST` / `PATCH` | `/api/dashboard/supply-orders` | Admin / Staff (order) / Supplier (fulfill) | Place and fulfill restock orders (marking `delivered` auto-increments clinic stock) |

### Educational Resources
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/resources` | Public | Search/filter pet health guides (`category`, `species`, `q`) |
| `GET` | `/api/resources/<id_or_slug>` | Public | Read full article content |
| `POST` | `/api/resources` | Vet / Admin | Publish a new educational resource |

### 24/7 Emergency Support
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/api/emergencies` | Public / User | Submit urgent triage ticket (`critical`, `urgent`, `moderate`); auto-assigns an available 24/7 emergency vet and returns triage guidance |
| `GET` | `/api/emergencies/<id_or_ticket>` | Public | Track ticket by ID or `EMG-XXXXXX` ticket code |
| `GET` | `/api/emergencies` | Vet / Admin | List active emergency tickets prioritized by severity |
| `PATCH` | `/api/emergencies/<id>` | Vet / Admin | Update triage status (`open`, `dispatched`, `in_progress`, `resolved`) or reassign vet |

### Contact Form
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/api/contact` | Public | Submit contact form (supports JSON `fetch` and standard HTML `<form>` POST) |
| `GET` | `/api/contact` | Admin | List contact submissions (optional `?status=new|read|resolved`) |
| `PATCH` | `/api/contact/<id>` | Admin | Update contact submission status |

---

## Running Tests

```bash
python -m unittest discover -s tests -t . -v
```
