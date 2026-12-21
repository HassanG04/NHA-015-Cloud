"""Regenerate from AWS's icon ZIP: python architecture/sandbox.py path/to/package.zip"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from zipfile import ZipFile
import xml.etree.ElementTree as X
import sys, base64, io, math
z=ZipFile(sys.argv[1])
Path('.tools').mkdir(exist_ok=True)
out=Path(__file__).parent
W,H=1940,1530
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
txt(40,16,'Mokhber  /  Cloud Foundations',34,'#FFFFFF')
txt(42,62,'NHA-015-Cloud     •     us-east-1     /     Three-hour sandbox     /     Two Availability Zones',16,'#CADDEB',False)
for x,t,c in [(1210,'Reader', '#8AC5FF'),(1410,'News jobs','#69E0C3'),(1630,'Control plane','#E3BBFF')]:
    arrow([(x,52),(x+44,52)],c,x==1630);txt(x+56,40,t,16,c)
box(28,124,1884,915,'#F6F9FC','#B6CBDB')
txt(52,138,'AWS   /   US EAST (N. VIRGINIA)',18)
box(423,259,1094,752,'#EDF4FA','#8FAEC5')
txt(445,273,'VPC   /   10.20.0.0/16',16)
for x,az,n in [(443,'A',0),(990,'B',1)]:
    box(x,406,506,582,'#FFFFFF','#ADC5D6')
    txt(x+40,418,'AVAILABILITY ZONE  '+az,16)
    for y,h,t,fill in [(456,131,'PUBLIC   /   10.20.'+str(n)+'.0/24','#E1F3ED'),(606,188,'PRIVATE WEB   /   10.20.'+str(10+n)+'.0/24','#E3EFFC'),(815,154,'PRIVATE DATABASE   /   10.20.'+str(20+n)+'.0/24','#F0EAF9')]:
        box(x+12,y,482,h,fill);txt(x+42,y+9,t,13,gray)
    node(x+114,492,280,'NAT-Gateway_48','NAT gateway '+az,'Outbound only')
    node(x+74,657,357,'Amazon-EC2_64','Streamlit on EC2  /  '+az,'t3.small   •   no public address')
    node(x+61,870,382,'Amazon-EC2_64','PostgreSQL 15  /  '+az,'Writer   •   10.20.20.10' if not n else 'Hot standby   •   10.20.21.10')
    arrow([(x+355,657),(x+355,568)],teal)
    arrow([(x+238,733),(x+238,779),(788 if not n else 1151,779)])
    arrow([(x+443,910),(x+454,910),(x+454,603),(x+385,603),(x+385,568)],teal)
box(788,758,363,42,'#FFFFFF','#688DAB')
txt(810,768,'Two-host connection   /   TLS 5432',17,blue)
arrow([(914,800),(914,856),(751,856),(751,870)])
arrow([(1030,800),(1030,856),(1200,856),(1200,870)])
txt(938,813,'Fallback',13,blue)
arrow([(886,914),(1051,914)],purple,True)
txt(916,872,'Synchronous',14,purple)
txt(925,890,'WAL replay',14,purple)
node(55,178,285,None,'01   Readers','Public demo   /   no login')
node(425,178,270,'Amazon-CloudFront_64','CloudFront','HTTPS + WebSockets')
node(775,178,370,'Internet-Gateway_48','Internet gateway','VPC internet edge')
node(738,308,460,'Application-Load-Balancer_48','02   Application Load Balancer','Public subnets A + B   •   HTTP 80')
node(55,308,315,'Amazon-CloudWatch_64','Amazon CloudWatch','ALB requests + fleet CPU')
arrow([(738,346),(370,346)],purple,True)
arrow([(340,216),(425,216)]);arrow([(695,216),(775,216)]);arrow([(960,254),(960,308)])
arrow([(213,384),(213,481)],purple,True)
txt(225,404,'25 req/min per host',14,purple)
txt(225,431,'or 55% CPU',14,purple)
for x,end in [(750,576),(1180,1123)]:
    lane=463 if x==750 else 1010
    arrow([(x,384),(x,396),(lane,396),(lane,646),(end,646),(end,657)])
txt(786,406,'03   HTTP 8501',14,blue)
node(55,481,315,'EC2-Auto-Scaling_64','EC2 Auto Scaling','2–4 servers across both zones')
arrow([(370,519),(397,519),(397,693),(517,693)],purple,True)
node(55,686,315,'Endpoints_48','S3 gateway endpoint','Private routes in both zones')
node(55,885,315,'Simple-Storage-Service_64','Amazon S3','Snapshots, index and members')
arrow([(504,910),(401,910),(401,727),(370,727)],teal)
arrow([(150,762),(150,885)],teal);arrow([(288,885),(288,762)],teal)
arrow([(312,686),(312,594),(430,594),(430,676),(517,676)],teal)
txt(58,650,'OBJECT STORAGE',14,teal)
node(1550,178,330,None,'Six news publishers','7 RSS feeds   /   3 via Google News')
arrow([(1145,216),(1190,216),(1190,158),(1715,158),(1715,178)],teal)
for x,X1 in [(695,705),(1244,1235)]:
    arrow([(x,492),(x,472),(X1,472),(X1,267),(1040 if x>900 else 888,267),(1040 if x>900 else 888,254)],teal)
txt(1550,312,'EVERY 15 MIN',15,teal)
node(1550,360,330,None,'1   Fetch RSS metadata','systemd timer on the writable node')
node(1550,505,330,None,'2   Archive JSON','Private S3 bucket via gateway endpoint')
node(1550,650,330,None,'3   Insert new URLs','PostgreSQL transaction   /   unique URL')
arrow([(1715,254),(1715,360)],teal)
arrow([(1715,436),(1715,505)],teal)
arrow([(1715,581),(1715,650)],teal)
txt(1550,770,'DATABASE RECOVERY',16,purple)
for j,t in enumerate(['Read from the surviving replica.','Confirm a stopped writer via EC2.','Fence in S3 before promotion.','Rebuild redundancy before reuse.']):
    txt(1550,810+j*39,t,16,navy,False)
box(28,1060,1884,270,'#F6F4FA','#C5BAD9')
txt(53,1076,'DEPLOYMENT AND OPERATIONS',17,purple)
for x,i,a,b in [(55,'CloudShell_64','AWS CloudShell','Run deployment bundle'),(420,'CloudFormation_64','CloudFormation','VPC, servers and load balancer'),(785,'Identity-and-Access-Management_64','Existing IAM profile','LabInstanceProfile   /   LabRole'),(1150,'Systems-Manager_64','Systems Manager','Private inspection and promotion'),(1515,None,'Session boundary','Sandbox cleanup removes all data')]:
    node(x,1132,328,i,a,b)
arrow([(383,1170),(420,1170)],purple,True)
txt(55,1240,'Each zone has private web and database subnets. The public load balancer accepts HTTP from CloudFront and direct readers. NAT gateways provide outbound access.',16,purple)
txt(55,1282,'Reader responses return over the same connection. PostgreSQL uses synchronous replication. Only a confirmed EC2 stop can trigger automatic promotion. S3 persists across instance replacement within this session.',15,gray,False)
box(28,1352,1884,150,'#EDF7F5','#A5CDC6')
txt(55,1366,'REGISTERED DOWNLOADS    /    SEPARATE HTTPS SITE',16,teal)
for x,i,a,b in [(55,None,'Dashboard link','Register or sign in with a code'),(460,'Amazon-CloudFront_64','CloudFront','HTTPS   /   no caching'),(876,'AWS-Lambda_64','Lambda function URL','AWS IAM   /   signed origin'),(1280,'Simple-Storage-Service_64','Same private S3 bucket','Member code hashes + processed index')]:
    node(x,1402,370 if x==1280 else 324,i,a,b)
for start,end in [(379,460),(784,876),(1200,1280)]:arrow([(start,1440),(end,1440)],teal)
txt(1683,1412,'CSV or JSON',16,teal)
txt(1683,1440,'Up to 250 records',14,gray,False)
X.ElementTree(doc).write(out/'Cloud-Foundations.drawio',encoding='utf-8',xml_declaration=True)
im.save(out/'Cloud-Foundations.png')
im.save(out/'Cloud-Foundations.pdf',resolution=120)
im.resize((1164,918)).save('.tools/check.png')
