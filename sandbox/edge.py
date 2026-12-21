"""Optional, independent HTTPS distributions for the sandbox. No custom domain needed."""
import json
from pathlib import Path
import sys

CACHE_OFF = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
ALL_VIEWER = "216adef6-5c7f-47e4-b989-5492eafa07d3"
EXCEPT_HOST = "b689b0a8-53d0-40ab-baf2-68738e2966ac"


def distribution(domain, private=False):
    origin = {"Id":"app","DomainName":domain,
              "CustomOriginConfig":{"OriginProtocolPolicy":"https-only" if private else "http-only",
                                    "OriginSSLProtocols":["TLSv1.2"]}}
    if private:
        origin["OriginAccessControlId"]={"Ref":"Access"}
    config = {"Enabled":True,"Comment":"Mokhber classroom "+("downloads" if private else "viewer"),
              "PriceClass":"PriceClass_100","ViewerCertificate":{"CloudFrontDefaultCertificate":True},
              "Origins":[origin],"DefaultCacheBehavior":{
                  "ViewerProtocolPolicy":"redirect-to-https","TargetOriginId":"app",
                  "AllowedMethods":["GET","HEAD","OPTIONS","PUT","PATCH","POST","DELETE"],
                  "CachePolicyId":CACHE_OFF,"OriginRequestPolicyId":EXCEPT_HOST if private else ALL_VIEWER}}
    return {"Type":"AWS::CloudFront::Distribution","Properties":{"DistributionConfig":config}}


def template(host, account, bucket, private=False):
    res={}
    if private:
        code=Path(__file__).with_name("downloads.py").read_text(encoding="utf-8")
        res["Handler"]={"Type":"AWS::Lambda::Function","Properties":{
            "Runtime":"python3.12","Handler":"index.handler","Timeout":10,"MemorySize":256,
            "Role":"arn:aws:iam::"+account+":role/LabRole","Code":{"ZipFile":code},
            "Environment":{"Variables":{"BUCKET":bucket}}}}
        res["Endpoint"]={"Type":"AWS::Lambda::Url","Properties":{
            "AuthType":"AWS_IAM","TargetFunctionArn":{"Fn::GetAtt":["Handler","Arn"]}}}
        host={"Fn::Select":[2,{"Fn::Split":["/",{"Fn::GetAtt":["Endpoint","FunctionUrl"]}]}]}
        res["Access"]={"Type":"AWS::CloudFront::OriginAccessControl","Properties":{
            "OriginAccessControlConfig":{"Name":"mokhber-downloads-"+account,
            "OriginAccessControlOriginType":"lambda","SigningBehavior":"always","SigningProtocol":"sigv4"}}}
        for action in ("InvokeFunctionUrl","InvokeFunction"):
            props={"Action":"lambda:"+action,"FunctionName":{"Ref":"Handler"},
                   "Principal":"cloudfront.amazonaws.com",
                   "SourceArn":{"Fn::Sub":"arn:aws:cloudfront::${AWS::AccountId}:distribution/${Site}"}}
            if action=="InvokeFunctionUrl":
                props["FunctionUrlAuthType"]="AWS_IAM"
            else:
                props["InvokedViaFunctionUrl"]=True
            res[action]={"Type":"AWS::Lambda::Permission","Properties":props}
    res["Site"]=distribution(host,private)
    return {"Resources":res,"Outputs":{"URL":{"Value":{"Fn::Sub":"https://${Site.DomainName}"}}}}


def main(action):
    import run
    name="mokhber-"+action
    if action=="status":
        for s in ("mokhber-viewer","mokhber-downloads"):
            try:
                st=run.cf.describe_stacks(StackName=s)["Stacks"][0]
                print(s,st["StackStatus"],run.params(st).get("URL",""))
                if st["StackStatus"].startswith(("ROLLBACK","CREATE_FAILED","UPDATE_ROLLBACK")):
                    for e in run.cf.describe_stack_events(StackName=s)["StackEvents"]:
                        if "FAILED" in e["ResourceStatus"]:
                            print(e["LogicalResourceId"], e.get("ResourceStatusReason","")[:350])
            except run.cf.exceptions.ClientError as e:
                print(s,e.response["Error"]["Code"])
        return
    if action not in ("viewer","downloads"):
        raise SystemExit("Choose viewer, downloads or status")
    host=run.params(run.stack())["URL"].split("/")[2]
    body=json.dumps(template(host,run.account,run.bucket,action=="downloads"))
    run.cf.validate_template(TemplateBody=body)
    run.cf.create_stack(StackName=name,TemplateBody=body,Tags=[{"Key":"Project","Value":"Mokhber-Foundations"}])
    print("Submitted",name)


if __name__=="__main__":
    main(sys.argv[1])

