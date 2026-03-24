"""Demo data seed — password: demo1234"""
import sqlite3, hashlib, os
from datetime import datetime, timedelta

DB = os.path.join("instance","raktsetu.db")
def h(v): return hashlib.sha256(v.encode()).hexdigest()

USERS  = [("Priya Sharma","priya@demo.com","123412341234"),
           ("Ravi Kumar","ravi@demo.com","234523452345"),
           ("Anjali Patil","anjali@demo.com","345634563456"),
           ("Suresh Rao","suresh@demo.com","456745674567"),
           ("Meena Deshmukh","meena@demo.com","567856785678"),
           ("Deepak Wagh","deepak@demo.com","678967896789")]
DONORS = [("O+","Latur","9876543210",18.4088,76.5604,120,1),
           ("O-","Latur","9876543211",18.4120,76.5650,200,1),
           ("A+","Latur","9876543212",18.4003,76.5500,45,0),
           ("B+","Nanded","9876543213",18.6711,77.2985,100,1),
           ("AB+","Latur","9876543214",18.4178,76.5488,95,1),
           ("B-","Latur","9876543215",18.4200,76.5700,180,1)]

def seed():
    conn=sqlite3.connect(DB); c=conn.cursor()
    pwd=h("demo1234"); now=datetime.now()
    for i,(name,email,aadhar) in enumerate(USERS):
        try:
            c.execute("INSERT INTO users(name,email,password_hash,aadhaar_hash)VALUES(?,?,?,?)",(name,email,pwd,h(aadhar)))
            uid=c.lastrowid
            bg,city,phone,lat,lon,days,avail=DONORS[i]
            ld=(now-timedelta(days=days)).strftime("%Y-%m-%d")
            c.execute("INSERT INTO donors(user_id,blood_group,city,phone,last_donation,latitude,longitude,is_available)VALUES(?,?,?,?,?,?,?,?)",(uid,bg,city,phone,ld,lat,lon,avail))
        except: pass
    c.execute("INSERT INTO activity_log(activity)VALUES(?)",("✅ RaktSetu v4 demo data loaded",))
    conn.commit(); conn.close()
    print("✅  Seeded. Login: priya@demo.com / demo1234")

if __name__=="__main__": seed()
