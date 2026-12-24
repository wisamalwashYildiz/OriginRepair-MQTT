import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle, Circle
from matplotlib.lines import Line2D
from pathlib import Path
plt.rcParams.update({'font.family':'DejaVu Sans','mathtext.fontset':'dejavusans','pdf.fonttype':42,'ps.fonttype':42})
fig=plt.figure(figsize=(12,8.1),facecolor='white')
ax=fig.add_axes([0,0,1,1]); ax.set_xlim(0,1200); ax.set_ylim(810,0); ax.axis('off')
NAVY='#20374A'; TEAL='#007D76'; RED='#B04342'; GRAY='#526473'; GOLD='#996514'; LT='#E5F3F0'; LR='#FBEDEC'; LG='#F2F6F8'; LY='#FCF4E5'; EDGE='#CAD6DA'
def txt(x,y,s,sz=14,color=NAVY,weight='normal',ha='left',va='center',**kw):
    ax.text(x,y,s,fontsize=sz,color=color,fontweight=weight,ha=ha,va=va,**kw)
def box(x,y,w,h,fc=LG,ec=EDGE,r=9):
    ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle=f'round,pad=0,rounding_size={r}',facecolor=fc,edgecolor=ec,linewidth=1.15))
def arr(x1,y1,x2,y2,color=NAVY,dash=False,lw=2.0):
    ax.add_patch(FancyArrowPatch((x1,y1),(x2,y2),arrowstyle='-|>',mutation_scale=13,linewidth=lw,color=color,linestyle=(0,(5,3)) if dash else 'solid',shrinkA=0,shrinkB=0))
def line(x1,y1,x2,y2,c,lw=1.2,ls='solid'): ax.plot([x1,x2],[y1,y2],color=c,lw=lw,ls=ls,solid_capstyle='round')
def heading(y,s): txt(30,y,s,19,weight='bold')
def server(x,y):
    for j in range(3):
        box(x-30,y+j*15,60,12,'white',NAVY,2)
        ax.add_patch(Circle((x-21,y+6+j*15),2.4,color=TEAL)); line(x-12,y+6+j*15,x+21,y+6+j*15,NAVY,.7)
def sensor(x,y,c):
    box(x-16,y-18,32,36,'white',c,5)
    ax.add_patch(Circle((x,y-3),9,edgecolor=c,facecolor='none',lw=1.4)); line(x,y-3,x+5,y-9,c,1.2); ax.add_patch(Circle((x,y+12),1.5,color=c))
def check(x,y,ok,c):
    if ok: 
        line(x-7,y,x-2,y+5,c,2.2); line(x-2,y+5,x+9,y-7,c,2.2)
    else:
        line(x-6,y-6,x+6,y+6,c,2.2); line(x-6,y+6,x+6,y-6,c,2.2)
# panel a
heading(32,'(a) Two publishers share one bridge')
line(812,32,850,32,TEAL,2.4); txt(859,32,'Required',13,TEAL)
line(997,32,1035,32,RED,2.4,(0,(5,3))); txt(1044,32,'Forbidden',13,RED)
box(230,72,250,195); box(752,72,220,195)
txt(355,92,'Upstream broker',14.5,weight='bold',ha='center'); txt(355,113,r'$B_u$',13,ha='center')
txt(862,92,'Downstream broker',12.8,weight='bold',ha='center'); txt(862,113,r'$B_d$',13,ha='center')
for yy,c,d in [(138,TEAL,False),(209,RED,True)]:
    sensor(60,yy,c); arr(81,yy,230,yy,c,d); arr(480,yy,752,yy,c,d); arr(972,yy,1064,yy,c,d)
txt(30,107,r'Publisher $p_r$',14,TEAL,'bold')
txt(30,240,r'Publisher $p_f$',14,RED,'bold')
txt(151,166,'plant/temp',11.5,GRAY,ha='center')
server(355,153); server(862,153)
txt(355,249,'Distinct identities',12.5,TEAL,'bold',ha='center')
txt(862,249,r'Both appear as $b$',12,RED,'bold',ha='center')
txt(616,92,'Shared bridge',14.5,weight='bold',ha='center'); txt(616,113,r'identity $b$',13.5,ha='center')
txt(616,173,'plant/temp → site/temp',14,ha='center')
box(1070,151,90,50,'white',NAVY,4); line(1085,186,1107,169,TEAL,1.5); line(1107,169,1124,179,TEAL,1.5); line(1124,179,1146,163,TEAL,1.5); line(1115,201,1115,211,NAVY); line(1099,211,1131,211,NAVY)
txt(1115,230,r'Subscriber $s$',13,weight='bold',ha='center')
txt(1115,250,'Both delivered',12,RED,'bold',ha='center')
# panel b
heading(307,'(b) Authorization observations in witness order')
txt(1170,307,'Conceptual single-path example',12,GRAY,ha='right')
cards=[(30,267,LT),(347,255,LY),(617,255,LY),(887,283,LY)]
for x,w,fc in cards: box(x,340,w,162,fc,'none',9)
# arrows and ORF transition
arr(297,420,347,420,GOLD,lw=1.7); arr(602,420,617,420,GOLD,lw=1.5); arr(872,420,887,420,GOLD,lw=1.5)
line(322,340,322,505,GOLD,1.6,(0,(4,4)))
txt(163.5,363,r'Publisher at $B_u$',15,weight='bold',ha='center')
txt(163.5,394,r'$(p_r,\ \mathrm{publish},\ \mathsf{plant/temp})$',13,TEAL,ha='center')
txt(163.5,427,r'$(p_f,\ \mathrm{publish},\ \mathsf{plant/temp})$',13,RED,ha='center')
txt(163.5,478,'DISTINGUISHABLE',12,TEAL,'bold',ha='center')
for x,w,head,principal,op,topic in [
(347,255,r'Bridge read at $B_u$','b','subscribe','plant/temp'),
(617,255,r'Bridge publish at $B_d$','b','publish','site/temp'),
(887,283,r'Subscriber at $B_d$','s','subscribe','site/temp')]:
    mid=x+w/2
    txt(mid,363,head,13.5,weight='bold',ha='center')
    txt(mid,397,rf'$({principal},\ \mathrm{{{op}}},$',13.5,ha='center')
    txt(mid,426,rf'$\mathsf{{{topic}}})$',13.5,ha='center')
    txt(mid,478,'INDISTINGUISHABLE',11.5,GOLD,'bold',ha='center')
txt(322,525,'ORF',15,GOLD,'bold',ha='center')
txt(322,546,'Origin-Repairability Frontier',11.5,GOLD,ha='center')
txt(1170,530,'Broker shown in heading; tuple = (principal, operation, topic).',11.4,GRAY,ha='right')
# panel c
heading(581,'(c) Repair placement dilemma')
check(921,581,True,NAVY); txt(939,581,'Delivered',11.5,GRAY)
check(1050,581,False,NAVY); txt(1067,581,'Blocked',11.5,GRAY)
for x,w,fc,head,rule,ok1,ok2,foot,cc in [
(30,364,LG,'Allow at downstream ACL',r'Allow $(b,\ \mathrm{publish},\ \mathsf{site/temp})$',1,1,'Forbidden delivery remains',RED),
(418,364,LR,'Deny at downstream ACL',r'Deny $(b,\ \mathrm{publish},\ \mathsf{site/temp})$',0,0,'Required delivery is lost',RED),
(806,364,LT,'Permitted upstream deny',r'Deny $(p_f,\ \mathrm{publish},\ \mathsf{plant/temp})$',1,0,'Required delivery preserved',TEAL)]:
    box(x,611,w,163,fc,'none',9)
    txt(x+w/2,632,head,14,cc if x!=30 else NAVY,'bold',ha='center')
    txt(x+w/2,657,rule,11.5,NAVY,ha='center')
    for yy,c,d,l,ok in [(689,TEAL,False,'Required',ok1),(722,RED,True,'Forbidden',ok2)]:
        txt(x+18,yy,l,12.5,c); arr(x+124,yy,x+w-57,yy,c,d,1.6); check(x+w-31,yy,ok,c)
    txt(x+w/2,754,foot,12.2,cc,'bold',ha='center')
txt(30,794,'ACL: access control list. Outcomes refer to fresh deliveries on the illustrated path.',11.2,GRAY)
p=Path(__file__).resolve().parent
stem=p/'Figure_1_Origin_Loss_Revised'
fig.savefig(str(stem)+'.pdf',facecolor='white')
fig.savefig(str(stem)+'.png',dpi=600,facecolor='white')
plt.close(fig)
