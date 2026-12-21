"""Generate a Cloud Foundations stack without IAM writes or RDS."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent
def ref(name):
    return {"Ref": name}

def attr(name, key):
    return {"Fn::GetAtt": [name, key]}

def template():
    resources = {}
    def add(name, kind, deps=None, **props):
        resources[name] = {"Type": "AWS::"+kind, "Properties":props}
        if deps:
            resources[name]["DependsOn"] = deps
        return ref(name)

    vpc = add("Network","EC2::VPC",CidrBlock="10.20.0.0/16", EnableDnsSupport=True, EnableDnsHostnames=True)
    igw = add("Internet","EC2::InternetGateway")
    add("Attachment","EC2::VPCGatewayAttachment",VpcId=vpc,InternetGatewayId=igw)
    pubrt=add("EdgeTable","EC2::RouteTable",VpcId=vpc)
    add("PublicRoute","EC2::Route",["Attachment"],RouteTableId=pubrt,GatewayId=igw,DestinationCidrBlock="0.0.0.0/0")
    tables=[]
    for i,zone in enumerate("AB"):
        az=ref("Zone"+zone)
        for tier,octet in [("Public",i),("Private",i+10),("Data",i+20)]:
            subnet=add(tier+zone,"EC2::Subnet",VpcId=vpc,AvailabilityZone=az,
                       CidrBlock=f"10.20.{octet}.0/24",MapPublicIpOnLaunch=False)
            if tier=="Public":
                address=add("Address"+zone,"EC2::EIP",["Attachment"],Domain="vpc")
                nat=add("Nat"+zone,"EC2::NatGateway",SubnetId=subnet,AllocationId=attr("Address"+zone,"AllocationId"))
                rt=add("Table"+zone,"EC2::RouteTable",VpcId=vpc)
                tables.append(rt)
                add("Outbound"+zone,"EC2::Route",RouteTableId=rt,NatGatewayId=nat,DestinationCidrBlock="0.0.0.0/0")
            add(tier+"Route"+zone,"EC2::SubnetRouteTableAssociation",
                SubnetId=subnet,RouteTableId=pubrt if tier=="Public" else rt)
    add("StoragePath","EC2::VPCEndpoint",VpcId=vpc,ServiceName="com.amazonaws.us-east-1.s3",RouteTableIds=tables)
    for name in ["Edge","Web","Db"]:
        add(name,"EC2::SecurityGroup",VpcId=vpc,GroupDescription="Mokhber "+name)
    for name,source,target,port in [("Readers",None,"Edge",80),("App","Edge","Web",8501),
                                    ("Read","Web","Db",5432),("Streaming","Db","Db",5432)]:
        src={"SourceSecurityGroupId":ref(source)} if source else {"CidrIp":"0.0.0.0/0"}
        add(name,"EC2::SecurityGroupIngress",GroupId=ref(target),IpProtocol="tcp",FromPort=port,ToPort=port,**src)

    def boot(role):
        script=(ROOT/"boot.sh").read_text().replace("ROLE_PLACEHOLDER",role)
        return {"Fn::Base64":{"Fn::Join":["",["#!/bin/bash\nexport BUCKET=",ref("Bucket"),"\n",script]]}}
    disk=[{"DeviceName":"/dev/xvda","Ebs":{"VolumeType":"gp2","VolumeSize":20,"DeleteOnTermination":True}}]
    for i,z in enumerate("AB"):
        add("Postgres"+z,"EC2::Instance",["Outbound"+z,"PublicRoute","StoragePath","DataRoute"+z,"Streaming"],
            ImageId=ref("Image"),InstanceType="t3.small",IamInstanceProfile="LabInstanceProfile",
            PrivateIpAddress=f"10.20.{20+i}.10",SubnetId=ref("Data"+z),SecurityGroupIds=[ref("Db")],
            BlockDeviceMappings=disk,MetadataOptions={"HttpTokens":"required"},
            UserData=boot("primary" if not i else "standby"),
            Tags=[{"Key":"Name","Value":"Mokhber-PG-"+z}])
    alb=add("LoadBalancer","ElasticLoadBalancingV2::LoadBalancer",["Attachment","PublicRoute"],
            Scheme="internet-facing",Type="application",Subnets=[ref("PublicA"),ref("PublicB")],SecurityGroups=[ref("Edge")],
            LoadBalancerAttributes=[{"Key":"idle_timeout.timeout_seconds","Value":"300"}])
    tg=add("Targets","ElasticLoadBalancingV2::TargetGroup",VpcId=vpc,Protocol="HTTP",Port=8501,
           HealthCheckPath="/_stcore/health",HealthCheckIntervalSeconds=15,HealthyThresholdCount=2,
           TargetGroupAttributes=[{"Key":"stickiness.enabled","Value":"true"},{"Key":"deregistration_delay.timeout_seconds","Value":"15"}])
    add("Http","ElasticLoadBalancingV2::Listener",LoadBalancerArn=alb,Protocol="HTTP",Port=80,
        DefaultActions=[{"Type":"forward","TargetGroupArn":tg}])
    launch=add("Launch","EC2::LaunchTemplate",LaunchTemplateData={
        "ImageId":ref("Image"),"InstanceType":"t3.small","IamInstanceProfile":{"Name":"LabInstanceProfile"},
        "NetworkInterfaces":[{"DeviceIndex":0,"AssociatePublicIpAddress":False,"Groups":[ref("Web")]}],
        "MetadataOptions":{"HttpTokens":"required"},"BlockDeviceMappings":disk,"UserData":boot("web")})
    group=add("Fleet","AutoScaling::AutoScalingGroup",["OutboundA","OutboundB","Http","StoragePath","PrivateRouteA","PrivateRouteB"],
        MinSize="2",DesiredCapacity="2",MaxSize="4",HealthCheckType="ELB",HealthCheckGracePeriod=900,
        VPCZoneIdentifier=[ref("PrivateA"),ref("PrivateB")],TargetGroupARNs=[tg],
        LaunchTemplate={"LaunchTemplateId":launch,"Version":attr("Launch","LatestVersionNumber")},
        Tags=[{"Key":"Name","Value":"Mokhber-Web","PropagateAtLaunch":True}])
    add("Growth","AutoScaling::ScalingPolicy",AutoScalingGroupName=group,PolicyType="TargetTrackingScaling",
        EstimatedInstanceWarmup=300,TargetTrackingConfiguration={"TargetValue":55,
        "PredefinedMetricSpecification":{"PredefinedMetricType":"ASGAverageCPUUtilization"}})
    label={"Fn::Join":["/",[attr("LoadBalancer","LoadBalancerFullName"),attr("Targets","TargetGroupFullName")]]}
    add("Traffic","AutoScaling::ScalingPolicy",AutoScalingGroupName=group,PolicyType="TargetTrackingScaling",
        EstimatedInstanceWarmup=300,TargetTrackingConfiguration={"TargetValue":25,
        "PredefinedMetricSpecification":{"PredefinedMetricType":"ALBRequestCountPerTarget","ResourceLabel":label}})
    return {"AWSTemplateFormatVersion":"2010-09-09","Resources":resources,
            "Parameters":{k:{"Type":"AWS::EC2::Image::Id" if k=="Image" else "String"} for k in ("ZoneA","ZoneB","Image","Bucket")},
            "Outputs":{"URL":{"Value":{"Fn::Join":["",["http://",attr("LoadBalancer","DNSName")]]}},
                       "Targets":{"Value":tg},"Group":{"Value":group},
                       "Primary":{"Value":ref("PostgresA")},"Standby":{"Value":ref("PostgresB")}}}

if __name__=="__main__":
    (ROOT/"cloud-foundations.json").write_text(json.dumps(template(),indent=2)+"\n")

