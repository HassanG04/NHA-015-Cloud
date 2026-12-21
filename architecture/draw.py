"""Regenerate from AWS's icon ZIP: python architecture/draw.py path/to/package.zip"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from zipfile import ZipFile
import xml.etree.ElementTree as X
import sys, base64, io, math
z=ZipFile(sys.argv[1])
Path('.tools').mkdir(exist_ok=True)
out=Path(__file__).parent
W,H=1940,1360
im=Image.new('RGB',(W,H),'#FFFFFF')
d=ImageDraw.Draw(im)
doc=X.Element('mxfile',host='app.diagrams.net')
page=X.SubElement(doc,'diagram',id='mokhber',name='Mokhber • AWS')
model=X.SubElement(page,'mxGraphModel',pageWidth=str(W),pageHeight=str(H),grid='1',page='1')
root=X.SubElement(model,'root')
X.SubElement(root,'mxCell',id='0')
X.SubElement(root,'mxCell',id='1',parent='0')
navy='#102B45'; blue='#1760AF'; teal='#08786C'; gray='#536A80'; purple='#77469F'
def cell(x,y,w,h,style,val='',parent='1'):
    id=str(len(root))
    c=X.SubElement(root,'mxCell',id=id,parent=parent,vertex='1',value=val,style=style)
    X.SubElement(c,'mxGeometry',x=str(x),y=str(y),width=str(w),height=str(h),**{'as':'geometry'})
    return id
def box(x,y,w,h,fill,stroke='none',radius=12,par='1',dx=0,dy=0):
    cell(x-dx,y-dy,w,h,f'rounded=1;absoluteArcSize=1;arcSize={radius*2};fillColor={fill};strokeColor={stroke};',parent=par)
    d.rounded_rectangle((x,y,x+w,y+h),radius,fill,outline=None if stroke=='none' else stroke)
def txt(x,y,t,size=16,color=navy,b=True,par='1',dx=0,dy=0):
    font=ImageFont.truetype('arialbd.ttf' if b else 'arial.ttf',size)
    width=math.ceil(d.textlength(t,font))+5
    cell(x-dx,y-dy,width,size+6,f'text;align=left;verticalAlign=middle;spacing=0;fontFamily=Arial;fontStyle={int(b)};fontSize={size};fontColor={color};strokeColor=none;fillColor=none;',t,par)
    d.text((x,y+(size+6)/2),t,font=font,fill=color,anchor='lm')
def node(x,y,w,icon,label,sub):
    g=cell(x,y,w,76,'group;')
    box(x,y,w,76,'#FFFFFF','#B7CAD8',10,g,x,y)
    offset=16
    if icon:
        key=next(k for k in z.namelist() if not k.startswith('__') and k.endswith(icon+'.png'))
        data=z.read(key)
        uri='data:image/png,'+base64.b64encode(data).decode()
        cell(12,15,46,46,'shape=image;aspect=fixed;image='+uri+';',parent=g)
        ic=Image.open(io.BytesIO(data)).convert('RGBA').resize((46,46),Image.Resampling.LANCZOS)
        im.paste(ic,(x+12,y+15),ic)
        offset=70
    txt(x+offset,y+14,label,17,navy,True,g,x,y)
    txt(x+offset,y+40,sub,14,gray,False,g,x,y)
def arrow(points,col=blue,dash=False):
    c=X.SubElement(root,'mxCell',id=str(len(root)),parent='1',edge='1',style=f'endArrow=block;endFill=1;strokeWidth=2;strokeColor={col};dashed={int(dash)};')
    geom=X.SubElement(c,'mxGeometry',relative='1',**{'as':'geometry'})
    for p,key in [(points[0],'sourcePoint'),(points[-1],'targetPoint')]:
        X.SubElement(geom,'mxPoint',x=str(p[0]),y=str(p[1]),**{'as':key})
    arr=X.SubElement(geom,'Array',**{'as':'points'})
    for x,y in points[1:-1]:X.SubElement(arr,'mxPoint',x=str(x),y=str(y))
    for (a,b),(x,y) in zip(points,points[1:]):
        l=math.hypot(x-a,y-b); u,v=(x-a)/l,(y-b)/l
        if dash:
            for i in range(0,int(l),12):d.line((a+u*i,b+v*i,a+u*min(l,i+7),b+v*min(l,i+7)),col,2)
        else:d.line((a,b,x,y),col,3)
    d.polygon([(x,y),(x-11*u+5*v,y-11*v-5*u),(x-11*u-5*v,y-11*v+5*u)],col)
box(0,0,W,102,navy,radius=0)
txt(40,16,'Mokhber  /  News intelligence',34,'#FFFFFF')
txt(42,62,'NHA-015-Cloud     •     AWS Academy     /     On-demand deployment     /     Two Availability Zones',16,'#CADDEB',False)
for x,t,c in [(1210,'Reader', '#8AC5FF'),(1410,'News jobs','#69E0C3'),(1630,'Control plane','#E3BBFF')]:
    arrow([(x,52),(x+44,52)],c,x==1630);txt(x+56,40,t,16,c)
box(28,124,1884,915,'#F6F9FC','#B6CBDB')
txt(52,138,'AWS REGION   /   Network and application',18)
box(423,259,1094,752,'#EDF4FA','#8FAEC5')
txt(445,273,'VPC   /   10.20.0.0/16',16)
for x,az,n in [(443,'A',0),(990,'B',1)]:
    box(x,406,506,582,'#FFFFFF','#ADC5D6')
    txt(x+40,418,'AVAILABILITY ZONE  '+az,16)
    for y,h,t,fill in [(456,131,'PUBLIC   /   10.20.'+str(n)+'.0/24','#E1F3ED'),(606,188,'PRIVATE TASKS   /   10.20.'+str(10+n)+'.0/24','#E3EFFC'),(815,154,'ISOLATED DATABASE   /   10.20.'+str(20+n)+'.0/24','#F0EAF9')]:
        box(x+12,y,482,h,fill);txt(x+42,y+9,t,13,gray)
    node(x+114,492,280,'NAT-Gateway_48','NAT gateway '+az,'Outbound only')
    node(x+25,657,216,'Fargate_64','Streamlit '+az,'Web + export API')
    node(x+263,657,216,'Fargate_64','Job capacity','Private workers')
    node(x+102,889,303,'Amazon-RDS_64','RDS PostgreSQL','Primary  •  pgvector' if not n else 'Standby  •  failover')
    arrow([(x+372,657),(x+372,568)],teal)
    arrow([(x+133,733),(x+133,775),(810 if not n else 1130,775)])
    arrow([(x+372,733),(x+372,748),(880 if not n else 1060,748),(880 if not n else 1060,760)],teal)
box(810,760,320,32,'#FFFFFF','#688DAB')
txt(842,765,'RDS writer endpoint   /   TLS 5432',15,blue)
arrow([(970,792),(970,871),(762,871),(762,889)])
arrow([(848,924),(1092,924)],purple,True);txt(878,890,'Synchronous replication',14,purple)
node(55,178,285,None,'01   Readers','Browser  /  HTTPS')
node(425,178,270,'Route-53_64','Route 53','DNS alias')
node(775,178,370,'Internet-Gateway_48','Internet gateway','VPC internet edge')
node(1235,178,274,'Certificate-Manager_64','ACM','TLS certificate')
node(738,308,460,'Application-Load-Balancer_48','02   Application Load Balancer','Public subnets A + B   •   HTTPS 443')
node(55,308,315,'Cognito_64','Amazon Cognito','Sign-in  /  verified exports only')
arrow([(340,216),(425,216)]);arrow([(695,216),(775,216)]);arrow([(960,254),(960,308)])
arrow([(1370,254),(1370,345),(1198,345)],purple,True)
arrow([(738,345),(370,345)],purple,True);txt(466,311,'/exports/*   •   sign-in',15,purple)
for x,end in [(750,576),(1180,1123)]:
    lane=463 if x==750 else 1010
    arrow([(x,384),(x,396),(lane,396),(lane,646),(end,646),(end,657)])
txt(786,406,'03   Private tasks',14,blue)
node(55,481,315,'Application-Auto-Scaling_64','Application Auto Scaling','CPU target   /   2–6 web tasks')
arrow([(370,519),(397,519),(397,693),(468,693)],purple,True)
node(55,686,315,'Endpoints_48','S3 gateway endpoint','Both private route tables')
node(55,885,315,'Simple-Storage-Service_64','Amazon S3','Raw   /   processed   /   state')
arrow([(706,699),(696,699),(696,806),(207,806),(207,762)],teal)
arrow([(1460,733),(1460,806),(696,806)],teal)
arrow([(150,762),(150,885)],teal);arrow([(288,885),(288,762)],teal)
txt(58,650,'OBJECT STORAGE',14,teal)
node(1550,178,330,None,'External services','Six publishers   /   Google Gemini')
arrow([(1145,216),(1190,216),(1190,158),(1715,158),(1715,178)],teal)
for x,X1 in [(695,705),(1244,1235)]:
    arrow([(x,492),(x,472),(X1,472),(X1,267),(1040 if x>900 else 888,267),(1040 if x>900 else 888,254)],teal)
node(1550,308,330,'EventBridge_64','EventBridge Scheduler','Every 15 min while active')
node(1550,453,330,'Step-Functions_64','AWS Step Functions','Parallel collection  /  retry')
node(1550,598,330,'Elastic-Container-Service_64','ECS on AWS Fargate','RunTask   /   either zone')
arrow([(1715,384),(1715,453)],teal);arrow([(1715,529),(1715,598)],teal)
arrow([(1550,636),(1528,636),(1528,693),(1469,693)],teal)
txt(1552,716,'BATCH SEQUENCE',15,teal)
for j,(a,b) in enumerate([('1    Collect','BBC, Guardian, NYT, Ahram, Gomhuria, Youm7'),('2    Process','Arabic  /  Gemini     •     English  /  Qwen'),('3    Load','MiniLM vectors  /  PostgreSQL via primary')]):
    txt(1552,758+j*78,a,17);txt(1552,785+j*78,b,14,gray,False)
box(28,1060,1884,270,'#F6F4FA','#C5BAD9')
txt(53,1076,'DELIVERY, ACCESS AND OPERATIONS',17,purple)
for x,i,a,b in [(55,None,'GitHub Actions','Terraform  /  OIDC'),(365,'Elastic-Container-Registry_64','Amazon ECR','Versioned images'),(680,'Identity-and-Access-Management_64','AWS IAM','Scoped task roles'),(995,'Secrets-Manager_64','Secrets Manager','API and DB credentials'),(1310,'CloudWatch_64','CloudWatch','Logs and alarms'),(1625,'Simple-Notification-Service_64','Amazon SNS','Operator alerts')]:
    node(x,1132,255,i,a,b)
arrow([(310,1170),(365,1170)],purple,True);arrow([(1565,1170),(1625,1170)],purple,True)
box(442,1071,1080,39,'#E8DFF4')
txt(710,1078,'ECS tasks   /   image pulls, roles, secrets and telemetry',16,purple)
for x in [493,807,1122,1437]:
    arrow(([(x,1132),(x,1110)] if x!=1437 else [(x,1110),(x,1132)]),purple,True)
txt(55,1240,'Release     Actions builds images → ECR → ECS     /     IAM and Secrets Manager protect task access     /     ECS, workflow and RDS metrics → CloudWatch → SNS',16,purple)
txt(55,1282,'Blue arrows follow the request after DNS resolution. Responses return over the same connection. Green arrows show job traffic. Only the RDS primary accepts writes.',15,gray,False)
X.ElementTree(doc).write(out/'Mokhber.drawio',encoding='utf-8',xml_declaration=True)
im.save(out/'Mokhber.png')
im.save(out/'Mokhber.pdf',resolution=120)
im.resize((1164,816)).save('.tools/check.png')
