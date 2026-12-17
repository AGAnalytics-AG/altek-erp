"""Demo data for ALTEK.

Everything here is invented: customers, suppliers, staff, prices and volumes.
Locations follow ALTEK's public showroom list. History older than ~6 weeks is
loaded as already-closed records; the last ~6 weeks are replayed day by day
through the real business rules (services.py), so stock, production, invoices
and payments all reconcile.
"""
import math
import os
import random
import secrets
from datetime import datetime, time, timedelta

from flask import g
from werkzeug.security import check_password_hash, generate_password_hash

from . import services as S
from .models import (
    ActivityLog, BomLine, Customer, Employee, Expense, Location, Payment, Product,
    ProductionOrder, PurchaseOrder, PurchaseOrderLine, SalesOrder, SupplierPayment,
    Supplier, User, db, now, today,
)

LIVE_DAYS = 45          # days replayed through the workflow
LABOR_FACTOR = S.LABOR_FACTOR

SUPPLIERS = [
    ("Aluminios Andinos S.A.S.", "Aluminium", "Bogotá", 45),
    ("Extrusiones del Valle S.A.S.", "Aluminium", "Cali", 30),
    ("Vidrios Templados de la Sabana", "Glass", "Funza", 30),
    ("Laminados EVA de Colombia Ltda.", "Glass", "Medellín", 30),
    ("Maderas Certificadas del Urabá", "Wood", "Turbo", 30),
    ("Tableros y Chapas Nacionales", "Wood", "Itagüí", 30),
    ("Piedra Sinterizada Importaciones S.A.S.", "Sintered stone", "Cartagena", 60),
    ("Textiles Náuticos de Colombia", "Textiles", "Medellín", 30),
    ("Fijaciones Industriales S.A.S.", "Hardware", "Bogotá", 30),
    ("Pinturas Electrostáticas del Centro", "Coatings", "Mosquera", 30),
    ("Automatización y Motores Pérgola", "Motors & electrical", "Bogotá", 30),
    ("Equipos de Cocina Exterior S.A.S.", "Appliances", "Barranquilla", 45),
    ("Empaques y Embalajes Cota", "Packaging", "Cota", 15),
]

# sku, name, category, uom, unit cost, reorder point, supplier index
RAW = [
    ("RM-AL-001", "Perfil aluminio 6063 tubular 50x50 mm", "Aluminium", "m", 38500, 400, 0),
    ("RM-AL-002", "Perfil aluminio rectangular 40x20 mm", "Aluminium", "m", 21800, 500, 0),
    ("RM-AL-003", "Perfil louver pérgola 200 mm", "Aluminium", "m", 96000, 250, 1),
    ("RM-AL-004", "Viga estructural aluminio 150x60 mm", "Aluminium", "m", 142000, 120, 1),
    ("RM-AL-005", "Lámina aluminio 3 mm", "Aluminium", "m²", 118000, 80, 0),
    ("RM-VD-001", "Vidrio templado 10 mm", "Glass", "m²", 168000, 70, 2),
    ("RM-VD-002", "Vidrio laminado 6+6 mm", "Glass", "m²", 235000, 60, 2),
    ("RM-VD-003", "Película EVA para laminado", "Glass", "m²", 28500, 150, 3),
    ("RM-MD-001", "Madera teca certificada", "Wood", "pie tablar", 24000, 600, 4),
    ("RM-MD-002", "Tablero MDF RH 18 mm", "Wood", "lámina", 168000, 60, 5),
    ("RM-MD-003", "Tablero melamínico 18 mm", "Wood", "lámina", 182000, 50, 5),
    ("RM-MD-004", "Chapa natural roble", "Wood", "m²", 54000, 150, 5),
    ("RM-PS-001", "Lámina piedra sinterizada 12 mm 320x160", "Sintered stone", "lámina", 2350000, 14, 6),
    ("RM-PS-002", "Lámina piedra sinterizada 6 mm 320x160", "Sintered stone", "lámina", 1640000, 8, 6),
    ("RM-TX-001", "Tela acrílica exterior solution-dyed", "Textiles", "m", 112000, 220, 7),
    ("RM-TX-002", "Espuma quick-dry 10 cm", "Textiles", "m²", 145000, 60, 7),
    ("RM-TX-003", "Cuerda náutica trenzada", "Textiles", "m", 6800, 1500, 7),
    ("RM-HW-001", "Kit tornillería inoxidable A2", "Hardware", "kit", 42000, 120, 8),
    ("RM-HW-002", "Bisagra cierre lento", "Hardware", "und", 18500, 250, 8),
    ("RM-HW-003", "Corredera full extension 50 cm", "Hardware", "par", 64000, 120, 8),
    ("RM-HW-004", "Manija aluminio 30 cm", "Hardware", "und", 36000, 180, 8),
    ("RM-HW-005", "Herraje pivotante para puerta", "Hardware", "kit", 640000, 6, 8),
    ("RM-PT-001", "Pintura electrostática poliéster", "Coatings", "kg", 46000, 350, 9),
    ("RM-EL-001", "Motor pérgola bioclimática", "Motors & electrical", "und", 2850000, 4, 10),
    ("RM-EL-002", "Sensor de lluvia y viento", "Motors & electrical", "und", 620000, 4, 10),
    ("RM-EL-003", "Tira LED exterior IP67", "Motors & electrical", "m", 38000, 200, 10),
    ("RM-CK-001", "Parrilla a gas acero inoxidable", "Appliances", "und", 6900000, 3, 11),
    ("RM-CK-002", "Lavaplatos acero inoxidable", "Appliances", "und", 780000, 4, 11),
    ("RM-CK-003", "Grifería monocomando", "Appliances", "und", 520000, 6, 11),
    ("RM-EM-001", "Kit embalaje (cartón, stretch, esquineros)", "Packaging", "kit", 58000, 120, 12),
]

# sku, name, line, category, uom, price, made-to-order, lead days, BOM [(raw sku suffix, qty)]
FINISHED = [
    ("OUT-SAL-001", "Sala YEAP Lounge 4 puestos", "Outdoor", "Salas", "und", 18900000, False, 15,
     [("AL-001", 14), ("AL-002", 10), ("PT-001", 6), ("TX-001", 18), ("TX-002", 4.5), ("HW-001", 2), ("EM-001", 2)]),
    ("OUT-SAL-002", "Sofá modular Cala 3 puestos", "Outdoor", "Salas", "und", 12500000, False, 12,
     [("AL-001", 10), ("PT-001", 4), ("TX-001", 12), ("TX-002", 3), ("HW-001", 1), ("EM-001", 1)]),
    ("OUT-SAL-003", "Sala esquinera Bahía 6 puestos", "Outdoor", "Salas", "und", 24800000, False, 18,
     [("AL-001", 20), ("AL-002", 14), ("PT-001", 8), ("TX-001", 26), ("TX-002", 6.5), ("HW-001", 3), ("EM-001", 3)]),
    ("OUT-SAL-004", "Poltrona Arena cuerda náutica", "Outdoor", "Salas", "und", 4900000, False, 10,
     [("AL-002", 6), ("PT-001", 2), ("TX-003", 90), ("TX-001", 3), ("TX-002", 0.6), ("HW-001", 1), ("EM-001", 1)]),
    ("OUT-COM-001", "Comedor Tayrona teca 6 puestos", "Outdoor", "Comedores", "und", 16400000, False, 15,
     [("MD-001", 110), ("AL-001", 8), ("PT-001", 3), ("HW-001", 2), ("EM-001", 2)]),
    ("OUT-COM-002", "Comedor Infinity piedra sinterizada 8 puestos", "Outdoor", "Comedores", "und", 16900000, False, 18,
     [("PS-001", 1), ("AL-001", 12), ("PT-001", 4), ("HW-001", 2), ("EM-001", 3)]),
    ("OUT-COM-003", "Silla Brisa aluminio y cuerda", "Outdoor", "Comedores", "und", 1890000, False, 8,
     [("AL-002", 5), ("PT-001", 1.2), ("TX-003", 40), ("HW-001", 0.5), ("EM-001", 0.5)]),
    ("OUT-COM-004", "Mesa auxiliar Coral", "Outdoor", "Comedores", "und", 1900000, False, 8,
     [("AL-002", 3), ("PS-002", 0.08), ("PT-001", 0.8), ("HW-001", 0.3), ("EM-001", 0.5)]),
    ("OUT-ASO-001", "Asoleadora Marea aluminio", "Outdoor", "Asoleadoras", "und", 5200000, False, 10,
     [("AL-001", 6), ("AL-002", 6), ("PT-001", 2.5), ("TX-001", 4), ("TX-002", 1.2), ("HW-001", 1), ("EM-001", 1)]),
    ("OUT-ASO-002", "Daybed Solaz con techo", "Outdoor", "Asoleadoras", "und", 14800000, False, 15,
     [("AL-001", 18), ("AL-002", 8), ("PT-001", 5), ("TX-001", 14), ("TX-002", 3.2), ("HW-001", 2), ("EM-001", 2)]),
    ("OUT-CEX-001", "Cocina exterior Fuego 3 m", "Outdoor", "Cocinas exteriores", "und", 58000000, True, 30,
     [("PS-001", 2), ("AL-001", 16), ("AL-005", 6), ("CK-001", 1), ("CK-002", 1), ("CK-003", 1), ("HW-002", 8),
      ("HW-004", 6), ("PT-001", 6), ("EM-001", 3)]),
    ("OUT-CEX-002", "Isla BBQ sinterizada 2.4 m", "Outdoor", "Cocinas exteriores", "und", 46000000, True, 28,
     [("PS-001", 1.5), ("AL-001", 12), ("AL-005", 4), ("CK-001", 1), ("HW-002", 4), ("HW-004", 4), ("PT-001", 4),
      ("EM-001", 2)]),
    ("OUT-PER-001", "Pérgola bioclimática louver 4x3 m", "Outdoor", "Pérgolas", "und", 49000000, True, 25,
     [("AL-003", 48), ("AL-004", 14), ("PT-001", 18), ("EL-001", 1), ("EL-002", 1), ("EL-003", 14), ("HW-001", 6),
      ("EM-001", 4)]),
    ("OUT-PER-002", "Pérgola louver motorizada 6x4 m", "Outdoor", "Pérgolas", "und", 92000000, True, 30,
     [("AL-003", 96), ("AL-004", 20), ("PT-001", 30), ("EL-001", 2), ("EL-002", 1), ("EL-003", 20), ("HW-001", 10),
      ("EM-001", 6)]),
    ("OUT-CMP-001", "Parasol lateral 3 m", "Outdoor", "Complementos", "und", 5600000, False, 8,
     [("AL-001", 4), ("TX-001", 9), ("PT-001", 1), ("HW-001", 1), ("EM-001", 1)]),
    ("OUT-CMP-002", "Matera Siberia grande", "Outdoor", "Complementos", "und", 1100000, False, 6,
     [("AL-005", 1.4), ("PT-001", 1), ("EM-001", 0.5)]),
    ("OUT-CMP-003", "Cojín exterior 50x50", "Outdoor", "Complementos", "und", 390000, False, 4,
     [("TX-001", 0.6), ("TX-002", 0.1)]),
    ("OUT-CMP-004", "Lámpara solar Faro", "Outdoor", "Complementos", "und", 590000, False, 6,
     [("AL-002", 1.5), ("EL-003", 1), ("PT-001", 0.3), ("EM-001", 0.3)]),
    ("IND-COC-001", "Cocina integral Nogal lineal 4 m", "Indoor", "Cocinas", "und", 52000000, True, 35,
     [("MD-002", 8), ("MD-004", 18), ("PS-001", 1.5), ("HW-002", 16), ("HW-003", 8), ("HW-004", 14), ("CK-002", 1),
      ("CK-003", 1), ("HW-001", 4), ("EM-001", 4)]),
    ("IND-COC-002", "Cocina en L Infinity sinterizada", "Indoor", "Cocinas", "und", 86000000, True, 40,
     [("MD-002", 12), ("MD-004", 26), ("PS-001", 3), ("HW-002", 22), ("HW-003", 12), ("HW-004", 18), ("CK-002", 1),
      ("CK-003", 1), ("HW-001", 6), ("EM-001", 6)]),
    ("IND-COC-003", "Isla de cocina Roble", "Indoor", "Cocinas", "und", 26000000, True, 30,
     [("MD-002", 5), ("MD-004", 12), ("PS-001", 1), ("HW-002", 6), ("HW-003", 4), ("HW-004", 6), ("HW-001", 2),
      ("EM-001", 2)]),
    ("IND-CLO-001", "Vestier aluminio y vidrio 3 m", "Indoor", "Closets", "und", 26000000, True, 25,
     [("AL-002", 30), ("VD-002", 6), ("MD-003", 6), ("HW-003", 6), ("HW-004", 6), ("EL-003", 8), ("PT-001", 4),
      ("HW-001", 3), ("EM-001", 3)]),
    ("IND-CLO-002", "Closet puertas corredizas 2.4 m", "Indoor", "Closets", "und", 14500000, True, 20,
     [("AL-002", 16), ("VD-001", 4), ("MD-003", 5), ("HW-003", 4), ("HW-001", 2), ("EM-001", 2)]),
    ("IND-BAN-001", "Mueble de baño flotante 1.2 m", "Indoor", "Baños", "und", 8200000, True, 18,
     [("MD-002", 1.5), ("MD-004", 3), ("PS-002", 0.4), ("HW-003", 2), ("HW-004", 2), ("CK-003", 1), ("EM-001", 1)]),
    ("IND-ENT-001", "Centro de entretenimiento lineal 3 m", "Indoor", "Centros de entretenimiento", "und", 12900000,
     True, 20, [("MD-002", 4), ("MD-004", 9), ("HW-002", 6), ("HW-004", 4), ("EL-003", 6), ("HW-001", 2), ("EM-001", 2)]),
    ("IND-BIB-001", "Vitrina aluminio y vidrio laminado", "Indoor", "Bibliotecas y vitrinas", "und", 9600000, False, 15,
     [("AL-002", 18), ("VD-002", 3.5), ("EL-003", 6), ("PT-001", 2.5), ("HW-001", 1), ("EM-001", 1)]),
    ("IND-BAR-001", "Estación de café Barista", "Indoor", "Bares y estaciones de café", "und", 11400000, True, 20,
     [("MD-002", 3), ("MD-004", 6), ("PS-002", 0.5), ("HW-002", 4), ("HW-003", 2), ("HW-004", 4), ("EL-003", 3),
      ("EM-001", 1)]),
    ("IND-PUE-001", "Puerta pivotante aluminio y vidrio", "Indoor", "Puertas y cerramientos", "und", 11900000, True, 20,
     [("AL-001", 10), ("VD-002", 3), ("HW-005", 1), ("PT-001", 3), ("HW-001", 1), ("EM-001", 1)]),
    ("IND-PUE-002", "Cerramiento en vidrio templado", "Indoor", "Puertas y cerramientos", "m²", 1190000, True, 12,
     [("VD-001", 1), ("AL-002", 2.2), ("PT-001", 0.4), ("HW-001", 0.2)]),
    ("IND-REV-001", "Revestimiento piedra sinterizada", "Indoor", "Revestimientos", "m²", 1450000, True, 12,
     [("PS-002", 0.22), ("HW-001", 0.1)]),
    ("HP-HOU-001", "ALTEK House módulo 36 m²", "House & Pergola", "Housing", "und", 189000000, True, 60,
     [("AL-004", 60), ("AL-001", 140), ("VD-002", 28), ("AL-005", 40), ("MD-004", 50), ("PT-001", 60), ("HW-005", 2),
      ("EL-003", 40), ("HW-001", 20), ("EM-001", 10)]),
    ("HP-HOU-002", "ALTEK House módulo 60 m²", "House & Pergola", "Housing", "und", 289000000, True, 75,
     [("AL-004", 95), ("AL-001", 220), ("VD-002", 45), ("AL-005", 64), ("MD-004", 80), ("PT-001", 95), ("HW-005", 3),
      ("EL-003", 64), ("HW-001", 32), ("EM-001", 16)]),
    ("HP-PER-001", "Pérgola adosada aluminio 3x3 m", "House & Pergola", "Pérgolas", "und", 18500000, True, 18,
     [("AL-003", 20), ("AL-004", 8), ("PT-001", 8), ("HW-001", 3), ("EM-001", 2)]),
    ("INF-MES-001", "Mesón piedra sinterizada (metro lineal)", "Infinity", "Mesones", "m", 1950000, True, 10,
     [("PS-001", 0.2), ("HW-001", 0.1)]),
    ("INF-LAM-001", "Lámina Infinity Calacatta 12 mm", "Infinity", "Láminas", "lámina", 8400000, False, 5,
     [("PS-001", 1), ("EM-001", 1)]),
    ("INF-MCE-001", "Mesa de centro Infinity", "Infinity", "Mesas", "und", 4200000, False, 12,
     [("PS-002", 0.25), ("AL-002", 4), ("PT-001", 1), ("EM-001", 1)]),
]

FIRST = ["Carolina", "Andrés", "Valentina", "Juan Pablo", "Mariana", "Santiago", "Daniela", "Camilo", "Laura",
         "Felipe", "Catalina", "Sebastián", "Natalia", "Alejandro", "Isabella", "Mateo", "Paula", "Nicolás",
         "Juliana", "David", "Ana María", "Carlos", "Manuela", "Esteban", "Sofía", "Jorge", "Luisa", "Diego",
         "María José", "Ricardo", "Adriana", "Tomás", "Lina", "Gabriel", "Verónica", "Óscar", "Diana", "Julián"]
LAST = ["Restrepo", "Gómez", "Rodríguez", "Martínez", "Uribe", "Londoño", "Vélez", "Ospina", "Echeverri",
        "Mejía", "Duque", "Castaño", "Gaviria", "Jaramillo", "Arango", "Botero", "Correa", "Salazar", "Cárdenas",
        "Herrera", "Pardo", "Rincón", "Cortés", "Lozano", "Barrios", "Navarro", "Pineda", "Zuluaga", "Sarmiento",
        "Vargas", "Rojas", "Moreno", "Ramírez", "Torres", "Suárez", "Mendoza", "Peña", "Acosta", "Villegas"]
PLACES = ["Brisas del Mar", "Mirador del Caribe", "Bosque Alto", "Altos del Retiro", "La Pradera", "Puerto Velero",
          "Cerros de Llanogrande", "Arrecife", "Mar de Leva", "Montecielo", "Tierra Grata", "Palmar del Río",
          "Reserva Natura", "Bahía Serena", "Valle Verde", "Alto de las Palmas"]

EXPORT = [("Casa Patio Design LLC", "Miami"), ("Terraza Living S.A.", "Ciudad de Panamá"),
          ("Outdoor Lux S.A. de C.V.", "Ciudad de México"), ("Jardín y Diseño SRL", "Santo Domingo"),
          ("Costa Living Inc.", "San José"), ("Andes Home Store S.A.C.", "Lima")]

EPS = ["Sura", "Sanitas", "Compensar", "Nueva EPS", "Salud Total", "Famisanar"]
FUNDS = ["Porvenir", "Protección", "Colfondos", "Skandia", "Colpensiones"]
BANKS = ["Bancolombia", "Davivienda", "Banco de Bogotá", "BBVA", "Banco de Occidente", "Banco Popular"]

# department, position, location code, salary, count, ARL class, contract
STAFF = [
    ("Administration", "General manager", "BOG", 32000000, 1, 1, "Salario integral"),
    ("Administration", "Finance director", "BOG", 16000000, 1, 1, "Indefinido"),
    ("Administration", "Accountant", "PLT", 7500000, 1, 1, "Indefinido"),
    ("Administration", "Accounting assistant", "PLT", 2600000, 2, 1, "Indefinido"),
    ("Administration", "HR manager", "PLT", 7000000, 1, 1, "Indefinido"),
    ("Administration", "Payroll analyst", "PLT", 3400000, 1, 1, "Indefinido"),
    ("Administration", "Purchasing coordinator", "PLT", 5200000, 1, 1, "Indefinido"),
    ("Administration", "Administrative assistant", "BOG", 2200000, 1, 1, "Término fijo"),
    ("Sales", "Commercial manager", "BOG", 14000000, 1, 1, "Indefinido"),
    ("Sales", "Contract projects director", "BOG", 11000000, 1, 1, "Indefinido"),
    ("Sales", "Export executive", "PLT", 8000000, 1, 1, "Indefinido"),
    ("Sales", "Sales advisor", "BOG", 3200000, 4, 1, "Indefinido"),
    ("Sales", "Sales advisor", "MED", 3000000, 3, 1, "Indefinido"),
    ("Sales", "Sales advisor", "BAQ", 2900000, 3, 1, "Indefinido"),
    ("Design", "Design architect", "BOG", 5500000, 2, 1, "Indefinido"),
    ("Design", "Industrial designer", "PLT", 6200000, 1, 1, "Indefinido"),
    ("Design", "Technical draftsperson", "PLT", 3600000, 1, 1, "Término fijo"),
    ("Production", "Plant manager", "PLT", 9000000, 1, 3, "Indefinido"),
    ("Production", "Production supervisor", "PLT", 4800000, 2, 4, "Indefinido"),
    ("Production", "Quality inspector", "PLT", 3600000, 2, 3, "Indefinido"),
    ("Production", "Aluminium cutter", "PLT", 2100000, 4, 4, "Indefinido"),
    ("Production", "Welder", "PLT", 2400000, 3, 4, "Indefinido"),
    ("Production", "Powder-coating operator", "PLT", 2200000, 3, 4, "Obra o labor"),
    ("Production", "Glass lamination operator", "PLT", 2300000, 2, 4, "Indefinido"),
    ("Production", "Carpenter", "PLT", 2400000, 4, 4, "Indefinido"),
    ("Production", "Stone fabricator", "PLT", 2600000, 2, 4, "Indefinido"),
    ("Production", "Upholsterer", "PLT", 2200000, 3, 3, "Indefinido"),
    ("Production", "Assembler", "PLT", 2000000, 4, 4, "Obra o labor"),
    ("Logistics", "Warehouse lead", "PLT", 4200000, 1, 3, "Indefinido"),
    ("Logistics", "Warehouse assistant", "PLT", 1900000, 2, 3, "Indefinido"),
    ("Logistics", "Driver", "PLT", 2300000, 2, 3, "Indefinido"),
    ("Installations", "Installations coordinator", "BOG", 4600000, 1, 4, "Indefinido"),
    ("Installations", "Installer", "BOG", 2500000, 4, 4, "Indefinido"),
    ("Installations", "Installer", "MED", 2500000, 1, 4, "Indefinido"),
    ("Installations", "Installer", "BAQ", 2500000, 1, 4, "Obra o labor"),
]


def seed_if_empty():
    if Location.query.first() is None:
        seed()


def ensure_admin():
    username = (os.environ.get("ADMIN_USERNAME") or "admin").strip()
    password = os.environ.get("ADMIN_PASSWORD")
    user = User.query.filter_by(username=username).first()
    if user is None:
        generated = not password
        if generated:
            password = secrets.token_urlsafe(12)
        user = User(username=username, full_name=os.environ.get("ADMIN_FULL_NAME") or "Administrator",
                    role="admin", password_hash=generate_password_hash(password))
        db.session.add(user)
        db.session.commit()
        if generated:
            from flask import current_app
            path = os.path.join(current_app.instance_path, "admin_password.txt")
            with open(path, "w") as fh:
                fh.write(f"username: {username}\npassword: {password}\n")
            print(f"[ALTEK ERP] Created admin user '{username}'. No ADMIN_PASSWORD was set, so a random one "
                  f"was generated and saved to {path}. Set ADMIN_PASSWORD to choose your own.", flush=True)
    elif password and not check_password_hash(user.password_hash, password):
        user.password_hash = generate_password_hash(password)
        user.active, user.role = True, "admin"
        db.session.commit()


def reset_demo_data():
    """Drop everything except user accounts, then reseed."""
    users = [(u.username, u.full_name, u.password_hash, u.role, u.active) for u in User.query.all()]
    db.session.remove()
    db.drop_all()
    db.create_all()
    for username, full_name, ph, role, active in users:
        db.session.add(User(username=username, full_name=full_name, password_hash=ph, role=role, active=active))
    db.session.commit()
    seed()


def _at(day, hour, rng):
    return datetime.combine(day, time(hour, rng.randint(0, 59)))


def seed(rng_seed=7):
    rng = random.Random(rng_seed)
    T = today()
    opening_day = T - timedelta(days=LIVE_DAYS + 1)
    g.user = None  # seeded history is attributed to the staff named below, not whoever clicked "reset"
    g.acting_as = "Data migration"

    # ---------------------------------------------------------------- locations
    locs = {
        "PLT": Location(code="PLT", name="Planta Siberia", kind="plant", city="Cota (Siberia)",
                        address="Km 1.5 al norte de la glorieta de Siberia, Parque Industrial Potrero Chico"),
        "BOG": Location(code="BOG", name="Showroom Bogotá", kind="showroom", city="Bogotá",
                        address="Carrera 11 #82-46"),
        "MED": Location(code="MED", name="Showroom Medellín", kind="showroom", city="Medellín",
                        address="Carrera 32 No. 13-49, Edificio C13, Of. 108"),
        "BAQ": Location(code="BAQ", name="Showroom Barranquilla", kind="showroom", city="Barranquilla",
                        address="Carrera 51b No. 82-283"),
    }
    db.session.add_all(locs.values())

    # ---------------------------------------------------------------- suppliers
    suppliers = []
    for i, (name, cat, city, terms) in enumerate(SUPPLIERS):
        fn, ln = rng.choice(FIRST), rng.choice(LAST)
        suppliers.append(Supplier(
            name=name, category=cat, city=city, payment_terms=terms,
            nit=f"{rng.randint(800, 901)}.{rng.randint(100, 999)}.{rng.randint(100, 999)}-{rng.randint(0, 9)}",
            contact_name=f"{fn} {ln}", email=f"ventas{i + 1}@example.com",
            phone=f"+57 3{rng.randint(0, 2)}{rng.randint(0, 9)} {rng.randint(100, 999)} {rng.randint(1000, 9999)}"))
    db.session.add_all(suppliers)
    db.session.flush()

    # ---------------------------------------------------------------- products & BOMs
    raw = {}
    for sku, name, cat, uom, cost, rop, si in RAW:
        p = Product(sku=sku, name=name, kind="raw", category=cat, uom=uom, unit_cost=cost,
                    reorder_point=rop, supplier_id=suppliers[si].id, lead_time_days=rng.randint(4, 12))
        raw[sku[3:]] = p
        db.session.add(p)
    finished = []
    for sku, name, line, cat, uom, price, mto, lead, bom in FINISHED:
        p = Product(sku=sku, name=name, kind="finished", line=line, category=cat, uom=uom, price=price,
                    made_to_order=mto, lead_time_days=lead,
                    reorder_point=0 if mto else (6 if price < 3e6 else 2))
        for rsku, q in bom:
            p.bom_lines.append(BomLine(component=raw[rsku], qty=q))
        p.unit_cost = round(sum(q * raw[r].unit_cost for r, q in bom) * LABOR_FACTOR, -3)
        finished.append(p)
        db.session.add(p)
    db.session.flush()

    # ---------------------------------------------------------------- customers
    customers = []
    showroom_codes = ["BOG", "BOG", "BOG", "MED", "MED", "BAQ", "BAQ"]
    city_for = {"BOG": ["Bogotá", "Bogotá", "Chía", "Cajicá", "La Calera"],
                "MED": ["Medellín", "Envigado", "Rionegro", "Llanogrande"],
                "BAQ": ["Barranquilla", "Cartagena", "Santa Marta", "Puerto Colombia"]}
    used = set()
    for i in range(130):
        r = rng.random()
        loc_code = rng.choice(showroom_codes)
        if r < 0.55:
            ctype = "Residential"
            fn, ln, ln2 = rng.choice(FIRST), rng.choice(LAST), rng.choice(LAST)
            name, contact = f"{fn} {ln} {ln2}", f"{fn} {ln}"
            id_type, idn, terms, credit = "CC", str(rng.randint(10_000_000, 1_099_999_999)), 0, 0
        elif r < 0.70:
            ctype = "Architect / Designer"
            a, b = rng.choice(LAST), rng.choice(LAST)
            name = rng.choice([f"Estudio {a} Arquitectos", f"Taller {a} Diseño Interior", f"{a} & {b} Arquitectura",
                               f"{a} Interiorismo S.A.S."])
            contact = f"{rng.choice(FIRST)} {a}"
            id_type, terms, credit = "NIT", rng.choice([0, 15]), rng.choice([0, 30e6, 60e6])
            idn = f"901.{rng.randint(100, 999)}.{rng.randint(100, 999)}-{rng.randint(0, 9)}"
        elif r < 0.85:
            ctype = "Contract (hotel / builder)"
            place = rng.choice(PLACES)
            name = rng.choice([f"Hotel {place} S.A.S.", f"Constructora {place} S.A.S.", f"Club Campestre {place}",
                               f"Conjunto Residencial {place} P.H.", f"Restaurante {place}"])
            contact = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            id_type, terms, credit = "NIT", rng.choice([30, 45, 60]), rng.choice([150e6, 300e6, 500e6])
            idn = f"900.{rng.randint(100, 999)}.{rng.randint(100, 999)}-{rng.randint(0, 9)}"
        elif r < 0.93:
            ctype = "Corporate"
            name = f"Inversiones {rng.choice(LAST)} {rng.choice(['S.A.S.', 'S.A.', '& Cía.'])}"
            contact = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            id_type, terms, credit = "NIT", 30, rng.choice([80e6, 120e6])
            idn = f"860.{rng.randint(100, 999)}.{rng.randint(100, 999)}-{rng.randint(0, 9)}"
        else:
            ctype = "Export distributor"
            name, city = EXPORT[i % len(EXPORT)]
            contact = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            id_type, idn, terms, credit = "Tax ID", f"EX-{rng.randint(100000, 999999)}", 45, 400e6
        if name in used:
            continue
        used.add(name)
        city = city if ctype == "Export distributor" else rng.choice(city_for[loc_code])
        c = Customer(code=f"CL-{len(customers) + 1:04d}", name=name, ctype=ctype, id_type=id_type, id_number=idn,
                     contact_name=contact, email=f"cliente{len(customers) + 1}@example.com",
                     phone=f"+57 3{rng.randint(0, 2)}{rng.randint(0, 9)} {rng.randint(100, 999)} {rng.randint(1000, 9999)}",
                     city=city, address=f"Calle {rng.randint(1, 140)} #{rng.randint(1, 99)}-{rng.randint(1, 99)}",
                     location=locs["PLT"] if ctype == "Export distributor" else locs[loc_code],
                     payment_terms=terms, credit_limit=credit,
                     created_at=datetime.combine(T - timedelta(days=rng.randint(60, 900)), time(9)))
        customers.append(c)
        db.session.add(c)

    # ---------------------------------------------------------------- employees
    employees = []
    n = 0
    for dept, pos, lc, salary, count, arl, contract in STAFF:
        for _ in range(count):
            n += 1
            fn, ln = rng.choice(FIRST), f"{rng.choice(LAST)} {rng.choice(LAST)}"
            hired = T - timedelta(days=rng.randint(90, 3600))
            e = Employee(code=f"EMP-{n:03d}", first_name=fn, last_name=ln,
                         doc_id=str(rng.randint(10_000_000, 1_099_999_999)), position=pos, department=dept,
                         location=locs[lc], hire_date=hired, contract_type=contract,
                         base_salary=round(salary * rng.uniform(0.95, 1.08), -4), arl_class=arl,
                         eps=rng.choice(EPS), pension_fund=rng.choice(FUNDS), bank=rng.choice(BANKS),
                         bank_account=f"{rng.randint(100, 999)}-{rng.randint(100000, 999999)}-{rng.randint(10, 99)}",
                         email=f"{fn.split()[0].lower()}.{ln.split()[0].lower()}{n}@example.com",
                         phone=f"+57 3{rng.randint(0, 2)}{rng.randint(0, 9)} {rng.randint(100, 999)} {rng.randint(1000, 9999)}")
            employees.append(e)
            db.session.add(e)
    # one recent hire to show prorated payroll
    employees[-1].hire_date = T.replace(day=1) + timedelta(days=9)
    db.session.flush()

    def staff(position, loc_code=None):
        pool = [e for e in employees if e.position == position and (loc_code is None or e.location.code == loc_code)]
        return rng.choice(pool) if pool else rng.choice(employees)

    reps = {code: [e for e in employees if e.position == "Sales advisor" and e.location.code == code]
            for code in ("BOG", "MED", "BAQ")}
    contract_dir = staff("Contract projects director")
    export_exec = staff("Export executive")
    plant_mgr = staff("Plant manager")
    buyer = staff("Purchasing coordinator")
    payroll_analyst = staff("Payroll analyst")
    warehouse_lead = staff("Warehouse lead")

    db.session.commit()

    # ---------------------------------------------------------------- order generator
    by_cat = {}
    for p in finished:
        by_cat.setdefault(p.category, []).append(p)

    def pick_lines(ctype):
        lines = []
        if ctype == "Contract (hotel / builder)":
            choices = [("Asoleadoras", 8, 40), ("Comedores", 6, 30), ("Salas", 2, 10), ("Complementos", 6, 30),
                       ("Pérgolas", 1, 3), ("Puertas y cerramientos", 20, 120), ("Revestimientos", 40, 200)]
            for cat, lo, hi in rng.sample(choices, rng.randint(1, 3)):
                p = rng.choice(by_cat[cat])
                qty = rng.randint(lo, hi) if p.price < 30e6 else rng.randint(1, 3)
                lines.append((p, qty, rng.choice([8, 10, 12, 15])))
        elif ctype == "Export distributor":
            for cat in rng.sample(["Salas", "Comedores", "Asoleadoras", "Complementos"], rng.randint(2, 3)):
                p = rng.choice(by_cat[cat])
                lines.append((p, rng.randint(4, 14), 18))
        elif ctype == "Architect / Designer":
            for cat in rng.sample(["Cocinas", "Closets", "Baños", "Bibliotecas y vitrinas", "Bares y estaciones de café",
                                   "Puertas y cerramientos", "Mesones", "Revestimientos"], rng.randint(1, 3)):
                p = rng.choice(by_cat[cat])
                qty = rng.randint(4, 30) if p.uom in ("m", "m²") else 1
                lines.append((p, qty, rng.choice([0, 5, 10])))
        else:
            if rng.random() < 0.025:
                lines.append((rng.choice(by_cat["Housing"]), 1, rng.choice([0, 3])))
                return lines
            pool = ["Salas", "Comedores", "Asoleadoras", "Complementos", "Complementos", "Cocinas exteriores",
                    "Pérgolas", "Cocinas", "Closets", "Mesas", "Centros de entretenimiento", "Láminas"]
            for cat in rng.sample(pool, rng.randint(1, 3)):
                p = rng.choice(by_cat[cat])
                qty = 1
                if p.category == "Complementos":
                    qty = rng.randint(2, 8)
                elif p.name.startswith("Silla"):
                    qty = rng.choice([4, 6, 8])
                elif p.uom in ("m", "m²"):
                    qty = rng.randint(3, 12)
                lines.append((p, qty, rng.choice([0, 0, 0, 5, 8])))
        merged = {}
        for p, q, d in lines:
            if p.id in merged:
                merged[p.id] = (p, merged[p.id][1] + q, d)
            else:
                merged[p.id] = (p, q, d)
        return list(merged.values())

    def rep_for(c):
        if c.ctype == "Contract (hotel / builder)":
            return contract_dir
        if c.ctype == "Export distributor":
            return export_exec
        return rng.choice(reps.get(c.location.code) or reps["BOG"])

    def channel_for(c):
        return {"Contract (hotel / builder)": "Contract", "Export distributor": "Export",
                "Architect / Designer": "Designer trade"}.get(c.ctype, "Showroom")

    def weight(c):
        return {"Residential": 6, "Architect / Designer": 3, "Contract (hotel / builder)": 2,
                "Corporate": 1, "Export distributor": 1}[c.ctype]

    cust_weights = [weight(c) for c in customers]
    season = {1: 0.7, 2: 0.8, 3: 0.95, 4: 1.0, 5: 1.05, 6: 1.15, 7: 1.0, 8: 0.95, 9: 1.0, 10: 1.1, 11: 1.3, 12: 1.4}

    def orders_today(day):
        lam = 1.1 * season[day.month] * (0.55 if day.weekday() == 6 else 1.0)
        k, p = 0, rng.random()
        # small Poisson draw
        cum, term = math.exp(-lam), math.exp(-lam)
        while p > cum and k < 8:
            k += 1
            term *= lam / k
            cum += term
        return k

    # ---------------------------------------------------------------- historical orders (closed)
    history_start = T - timedelta(days=430)
    cutoff = opening_day - timedelta(days=1)
    hist_delivered = []
    day = history_start
    while day <= cutoff:
        for _ in range(orders_today(day)):
            c = rng.choices(customers, cust_weights)[0]
            lines = [dict(product=p, qty=q, unit_price=p.price, discount_pct=d) for p, q, d in pick_lines(c.ctype)]
            o = SalesOrder(number=S.next_number("sales_order", "PV-"), customer=c, location=c.location,
                           channel=channel_for(c), sales_rep=rep_for(c), order_date=day,
                           created_by="Data migration", created_at=_at(day, rng.randint(9, 18), rng))
            db.session.add(o)
            S.set_order_lines(o, lines)
            lead = max(p["product"].lead_time_days for p in lines)
            o.promised_date = day + timedelta(days=lead + 7)
            if rng.random() < 0.07:
                o.status = "Cancelled"
                o.cancel_reason = rng.choice(["Quote expired", "Client chose another option", "Project postponed"])
                continue
            o.confirmed_at = day + timedelta(days=rng.randint(1, 6))
            o.delivered_at = o.confirmed_at + timedelta(days=lead + rng.randint(-2, 6))
            if o.delivered_at >= T:
                o.delivered_at = T - timedelta(days=rng.randint(1, 6))
            o.status = "Delivered"
            o.installation = any(l.product.made_to_order for l in o.lines)
            hist_delivered.append(o)
        day += timedelta(days=1)
    db.session.flush()

    hist_delivered.sort(key=lambda o: o.delivered_at)
    for o in hist_delivered:
        o.invoice_number = S.next_number("invoice", "FE-")
        o.invoice_date = o.delivered_at
        o.due_date = o.delivered_at + timedelta(days=o.customer.payment_terms or 0)
        prepaid = o.customer.payment_terms == 0
        if prepaid:
            dep = round(o.total * 0.5, -3)
            db.session.add(Payment(order=o, at=o.confirmed_at, amount=dep, method=rng.choice(["Bank transfer", "PSE", "Credit card"]),
                                   reference=f"Anticipo {o.number}", user_name=o.sales_rep.full_name))
            pay_day = o.delivered_at + timedelta(days=rng.choice([0, 0, 0, 2, 5]))
            db.session.add(Payment(order=o, at=pay_day, amount=round(o.total - dep, 2),
                                   method=rng.choice(["Bank transfer", "PSE", "Credit card", "Debit card"]),
                                   reference=f"Saldo {o.number}", user_name=o.sales_rep.full_name))
        else:
            late = rng.choice([0, 0, 0, 3, 8, 15, 30, 75])
            pay_day = o.due_date + timedelta(days=late - rng.randint(0, 5))
            if pay_day <= T and rng.random() > 0.04:
                db.session.add(Payment(order=o, at=pay_day, amount=o.total, method="Bank transfer",
                                       reference=f"Pago {o.invoice_number}", user_name="Cartera"))

    # historical purchase orders (received and mostly paid)
    day = history_start
    while day <= cutoff:
        for _ in range(rng.choice([0, 1, 1, 2])):
            sup = rng.choice(suppliers[:-1] + suppliers)
            items = [p for p in raw.values() if p.supplier_id == sup.id]
            po = PurchaseOrder(number=S.next_number("purchase", "OC-"), supplier=sup, location=locs["PLT"],
                               status="Received", order_date=day, created_by=buyer.full_name,
                               created_at=_at(day, 9, rng))
            for p in rng.sample(items, min(len(items), rng.randint(1, 3))):
                q = max(round((p.reorder_point or 10) * rng.uniform(0.8, 2.0)), 1)
                po.lines.append(PurchaseOrderLine(product=p, qty=q, unit_cost=p.unit_cost * rng.uniform(0.96, 1.04),
                                                  received_qty=q))
            S.recalc_po(po)
            po.expected_date = day + timedelta(days=rng.randint(4, 12))
            po.received_date = min(po.expected_date + timedelta(days=rng.randint(-1, 3)), cutoff)
            po.due_date = po.received_date + timedelta(days=sup.payment_terms)
            db.session.add(po)
            if po.due_date <= T - timedelta(days=rng.randint(0, 10)):
                db.session.add(SupplierPayment(po=po, at=po.due_date, amount=round(po.total * 1.19, 2),
                                               method="Bank transfer", reference=f"Pago {po.number}",
                                               user_name="Tesorería"))
        day += timedelta(days=rng.choice([2, 3, 4]))

    db.session.add(ActivityLog(at=datetime.combine(opening_day, time(7, 0)), user_name="Data migration",
                               action="Imported history", entity="system",
                               detail=f"{len(hist_delivered)} closed sales orders and purchase history loaded"))
    db.session.commit()

    # ---------------------------------------------------------------- opening stock
    g.acting_as = warehouse_lead.full_name
    open_at = datetime.combine(opening_day, time(7, 30))
    for p in raw.values():
        S.move_stock(p, locs["PLT"], round((p.reorder_point or 10) * rng.uniform(2.2, 4.0), 0),
                     "opening", "OPENING", at=open_at, note="Opening balance (physical count)")
    for p in finished:
        if p.made_to_order:
            continue
        S.move_stock(p, locs["PLT"], rng.randint(3, 14) if p.price < 6e6 else rng.randint(1, 5),
                     "opening", "OPENING", at=open_at, note="Opening balance (physical count)")
        for code in ("BOG", "MED", "BAQ"):
            if rng.random() < 0.8:
                S.move_stock(p, locs[code], rng.randint(1, 6) if p.price < 3e6 else rng.randint(1, 2),
                             "opening", "OPENING", at=open_at, note="Showroom stock and display pieces")
    db.session.commit()

    # ---------------------------------------------------------------- live replay
    confirm_on, deliver_after, pay_on, receive_on = {}, {}, {}, {}
    current = now()
    for offset in range(LIVE_DAYS, -1, -1):
        day = T - timedelta(days=offset)
        is_today = offset == 0

        def ok(dt):
            return not is_today or dt <= current

        # 07:00 — production floor
        at = _at(day, 7, rng)
        if ok(at):
            g.acting_as = plant_mgr.full_name
            started = 0
            for po in (ProductionOrder.query.filter_by(status="Planned")
                       .order_by(ProductionOrder.due_date).all()):
                if po.planned_start and po.planned_start <= day and started < 7:
                    try:
                        S.start_production(po, at=at)
                        started += 1
                    except S.BusinessError:
                        pass
            for po in ProductionOrder.query.filter(ProductionOrder.status.in_(("In Progress", "Quality Check"))).all():
                span = max(3, round(po.product.lead_time_days * 0.7))
                elapsed = (day - po.started_at.date()).days
                if po.status == "Quality Check" and rng.random() < 0.75:
                    S.complete_production(po, at=at + timedelta(hours=6))
                elif po.status == "In Progress":
                    if elapsed >= span:
                        S.send_to_qc(po, at=at + timedelta(hours=3))
                    else:
                        stages = stages_for(po.product)
                        po.stage = stages[min(int(elapsed / span * len(stages)), len(stages) - 1)]

        # Monday 08:00 — purchasing run from MRP
        at = _at(day, 8, rng)
        if day.weekday() == 0 and ok(at):
            g.acting_as = buyer.full_name
            by_supplier = {}
            for row in S.material_requirements():
                if row["suggested"] > 0:
                    by_supplier.setdefault(row["product"].supplier_id, []).append(row)
            for sid, rows in by_supplier.items():
                sup = db.session.get(Supplier, sid)
                po = PurchaseOrder(number=S.next_number("purchase", "OC-"), supplier=sup, location=locs["PLT"],
                                   status="Draft", created_by=buyer.full_name, created_at=at,
                                   expected_date=day + timedelta(days=rng.randint(4, 9)),
                                   notes="Generated from material planning")
                for r in rows:
                    po.lines.append(PurchaseOrderLine(product=r["product"], qty=r["suggested"],
                                                      unit_cost=r["product"].unit_cost))
                S.recalc_po(po)
                db.session.add(po)
                db.session.flush()
                if not (is_today and rng.random() < 0.5):
                    S.mark_po_ordered(po, at=at)
                    receive_on[po.id] = po.expected_date

        # 09:00–18:00 — new quotes, confirmations
        g.acting_as = None
        for _ in range(orders_today(day)):
            at = _at(day, rng.randint(9, 17), rng)
            if not ok(at):
                continue
            c = rng.choices(customers, cust_weights)[0]
            rep = rep_for(c)
            g.acting_as = rep.full_name
            lines = [dict(product=p, qty=q, unit_price=p.price, discount_pct=d) for p, q, d in pick_lines(c.ctype)]
            lead = max(l["product"].lead_time_days for l in lines)
            o = S.create_order(c, c.location, lines, channel=channel_for(c), sales_rep=rep,
                               promised_date=day + timedelta(days=lead + 7),
                               installation=any(l["product"].made_to_order for l in lines),
                               install_address=c.address, at=at)
            r = rng.random()
            if r < 0.80:
                confirm_on[o.id] = day + timedelta(days=rng.randint(1, 5))
            elif r < 0.88:
                confirm_on[o.id] = ("cancel", day + timedelta(days=rng.randint(5, 15)))

        at = _at(day, 11, rng)
        if ok(at):
            for oid, when in list(confirm_on.items()):
                o = db.session.get(SalesOrder, oid)
                if isinstance(when, tuple):
                    if when[1] <= day and o.status == "Quote":
                        g.acting_as = o.sales_rep.full_name
                        S.cancel_order(o, rng.choice(["Quote expired", "Client chose another option"]))
                        confirm_on.pop(oid)
                    continue
                if when <= day and o.status == "Quote":
                    g.acting_as = o.sales_rep.full_name
                    S.confirm_order(o, at=at)
                    confirm_on.pop(oid)
                    if o.customer.payment_terms == 0:
                        S.add_payment(o, round(o.total * 0.5, -3), rng.choice(["Bank transfer", "PSE", "Credit card"]),
                                      f"Anticipo {o.number}", at=at + timedelta(minutes=20))
                    elif rng.random() < 0.5:
                        S.add_payment(o, round(o.total * 0.3, -3), "Bank transfer", f"Anticipo {o.number}",
                                      at=at + timedelta(minutes=30))
                    deliver_after[o.id] = rng.randint(1, 4)

        # 14:00 — goods receipts
        at = _at(day, 14, rng)
        if ok(at):
            g.acting_as = warehouse_lead.full_name
            for po_id, when in list(receive_on.items()):
                if when <= day:
                    po = db.session.get(PurchaseOrder, po_id)
                    qtys = {l.id: l.remaining for l in po.lines}
                    if rng.random() < 0.12:  # supplier short-ships one line
                        l0 = po.lines[0]
                        qtys[l0.id] = round(l0.remaining * 0.6)
                        receive_on[po_id] = day + timedelta(days=4)
                    else:
                        receive_on.pop(po_id)
                    S.receive_po(po, qtys, at=at)

        # 16:00 — dispatch and collections
        at = _at(day, 16, rng)
        if ok(at):
            for o in SalesOrder.query.filter_by(status="Ready").all():
                wait = deliver_after.get(o.id, 2)
                if wait <= 0:
                    g.acting_as = o.sales_rep.full_name
                    try:
                        S.deliver_order(o, at=at)
                    except S.BusinessError:
                        continue
                    if o.customer.payment_terms == 0 and rng.random() < 0.85:
                        S.add_payment(o, o.balance, rng.choice(["Bank transfer", "PSE", "Credit card", "Debit card"]),
                                      f"Saldo {o.number}", at=at + timedelta(minutes=15))
                    elif o.customer.payment_terms:
                        pay_on[o.id] = o.due_date + timedelta(days=rng.choice([-3, 0, 2, 6, 20]))
                else:
                    deliver_after[o.id] = wait - 1
            for oid, when in list(pay_on.items()):
                if when <= day:
                    o = db.session.get(SalesOrder, oid)
                    g.acting_as = "Cartera"
                    if o.balance > 0:
                        S.add_payment(o, o.balance, "Bank transfer", f"Pago {o.invoice_number}", at=at)
                    pay_on.pop(oid)
            # pay suppliers whose invoices fall due
            g.acting_as = "Tesorería"
            for po in PurchaseOrder.query.filter(PurchaseOrder.status.in_(("Received", "Partially Received"))).all():
                if po.due_date and po.due_date <= day and po.balance > 1 and rng.random() < 0.7:
                    S.add_supplier_payment(po, po.balance, "Bank transfer", f"Pago {po.number}", at=at)
        db.session.commit()

    # a few showroom replenishment orders for stock
    g.acting_as = plant_mgr.full_name
    for p in rng.sample([p for p in finished if not p.made_to_order], 4):
        S.create_production_order(p, rng.randint(2, 6), at=_at(T - timedelta(days=1), 9, rng),
                                  notes="Replenish showroom stock")
    db.session.commit()

    # ---------------------------------------------------------------- expenses
    g.acting_as = "Contabilidad"
    month = T.replace(day=1)
    months = []
    for _ in range(14):
        months.append(month)
        month = (month - timedelta(days=1)).replace(day=1)
    exp_rows = [
        ("Rent", "BOG", 38e6, "Arrendamientos Chicó S.A.S.", "Showroom rent"),
        ("Rent", "MED", 22e6, "Inmobiliaria El Poblado", "Showroom rent"),
        ("Rent", "BAQ", 18e6, "Inversiones Alto Prado", "Showroom rent"),
        ("Rent", "PLT", 65e6, "Parque Industrial Potrero Chico", "Plant lease"),
        ("Utilities", "PLT", 27e6, "Enel / EAAB", "Energy and water — plant"),
        ("Utilities", "BOG", 4.2e6, "Enel / EAAB", "Energy and water"),
        ("Utilities", "MED", 3.1e6, "EPM", "Energy and water"),
        ("Utilities", "BAQ", 3.4e6, "Air-e / Triple A", "Energy and water"),
        ("Marketing", "BOG", 32e6, "Agencia Creativa Norte", "Digital campaigns and content"),
        ("Marketing", "MED", 9e6, "Revista Casa & Diseño", "Print and events"),
        ("Freight & logistics", "PLT", 21e6, "Transportes Sabana S.A.S.", "National deliveries"),
        ("Maintenance", "PLT", 7.5e6, "Mantenimiento Industrial MIC", "Machinery maintenance"),
        ("Software & IT", "PLT", 6.2e6, "Varios", "Licences, cloud, connectivity"),
        ("Professional services", "BOG", 11e6, "Auditores Asociados", "Audit, legal and tax advisory"),
        ("Travel", "BOG", 4.8e6, "Agencia de Viajes", "Client visits and trade fairs"),
    ]
    for m in months:
        for cat, lc, amount, vendor, desc in exp_rows:
            d = m + timedelta(days=rng.randint(2, 25))
            if d > T:
                continue
            db.session.add(Expense(at=d, category=cat, location=locs[lc], vendor=vendor, description=desc,
                                   amount=round(amount * rng.uniform(0.85, 1.18), -3), user_name="Contabilidad"))
    db.session.commit()

    # ---------------------------------------------------------------- payroll
    g.acting_as = payroll_analyst.full_name
    m = T.replace(day=1)
    periods = []
    for _ in range(13):
        periods.append((m.year, m.month))
        m = (m - timedelta(days=1)).replace(day=1)
    for y, mo in reversed(periods):
        start, end = S.month_bounds(y, mo)
        created = datetime.combine(min(end - timedelta(days=4), T), time(10))
        run = S.create_payroll_run(y, mo, at=created)
        for s in run.slips:
            if s.employee.department in ("Production", "Installations", "Logistics") and rng.random() < 0.45:
                s.overtime_hours = rng.choice([4, 6, 8, 10, 12, 16])
            if rng.random() < 0.06:
                s.other_deductions = rng.choice([150000, 250000, 400000])  # payroll loans, libranzas
        S.recalc_run(run)
        if end < T:
            S.approve_run(run, at=datetime.combine(end - timedelta(days=2), time(15)))
            S.pay_run(run, at=datetime.combine(end, time(11)))
    db.session.commit()
    g.acting_as = None


def stages_for(product):
    first = S.first_stage(product)
    if first == "Stone fabrication":
        return ["Stone fabrication", "Assembly"]
    if first == "Carpentry":
        return ["Carpentry", "Stone fabrication", "Assembly"]
    if product.category in ("Salas", "Asoleadoras", "Complementos"):
        return ["Aluminium cutting", "Powder coating", "Upholstery", "Assembly"]
    if product.category in ("Bibliotecas y vitrinas", "Puertas y cerramientos", "Closets"):
        return ["Aluminium cutting", "Powder coating", "Glass lamination", "Assembly"]
    return ["Aluminium cutting", "Powder coating", "Assembly"]
