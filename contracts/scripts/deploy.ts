import { ethers } from "hardhat";
import * as fs from "fs";
import * as path from "path";

async function main() {
  const [deployer] = await ethers.getSigners();
  const recorderAddress = process.env.CHAIN_RECORDER_ADDRESS || deployer.address;

  console.log("Deploying MediLink Audit Contracts with:", deployer.address);
  console.log("Authorized recorder role:", recorderAddress);

  const HospitalRegistry = await ethers.getContractFactory("HospitalRegistry");
  const hospitalRegistry = await HospitalRegistry.deploy(deployer.address, { gasPrice: 0 });
  await hospitalRegistry.waitForDeployment();

  const RequestLedger = await ethers.getContractFactory("RequestLedger");
  const requestLedger = await RequestLedger.deploy(deployer.address, recorderAddress, { gasPrice: 0 });
  await requestLedger.waitForDeployment();

  const ConsentRegistry = await ethers.getContractFactory("ConsentRegistry");
  const consentRegistry = await ConsentRegistry.deploy(deployer.address, recorderAddress, { gasPrice: 0 });
  await consentRegistry.waitForDeployment();

  const ReportRegistry = await ethers.getContractFactory("ReportRegistry");
  const reportRegistry = await ReportRegistry.deploy(deployer.address, recorderAddress, { gasPrice: 0 });
  await reportRegistry.waitForDeployment();

  const deployment = {
    network: (await ethers.provider.getNetwork()).chainId.toString(),
    deployer: deployer.address,
    recorder: recorderAddress,
    contracts: {
      HospitalRegistry: await hospitalRegistry.getAddress(),
      RequestLedger: await requestLedger.getAddress(),
      ConsentRegistry: await consentRegistry.getAddress(),
      ReportRegistry: await reportRegistry.getAddress(),
    },
  };

  const outPath = path.join(__dirname, "..", "deployments.json");
  fs.writeFileSync(outPath, JSON.stringify(deployment, null, 2));
  console.log("Deployment manifest written to:", outPath);
  console.log(deployment);
}

main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
