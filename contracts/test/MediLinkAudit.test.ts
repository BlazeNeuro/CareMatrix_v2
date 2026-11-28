import { expect } from "chai";
import { ethers } from "hardhat";
import { time } from "@nomicfoundation/hardhat-network-helpers";

describe("MediLink Permissioned Audit Contracts (Zero Gas, Zero PII)", function () {
  async function deployFixture() {
    const [admin, recorder, outsider] = await ethers.getSigners();

    const HospitalRegistry = await ethers.getContractFactory("HospitalRegistry");
    const hospitalRegistry = await HospitalRegistry.deploy(admin.address);

    const RequestLedger = await ethers.getContractFactory("RequestLedger");
    const requestLedger = await RequestLedger.deploy(admin.address, recorder.address);

    const ConsentRegistry = await ethers.getContractFactory("ConsentRegistry");
    const consentRegistry = await ConsentRegistry.deploy(admin.address, recorder.address);

    const ReportRegistry = await ethers.getContractFactory("ReportRegistry");
    const reportRegistry = await ReportRegistry.deploy(admin.address, recorder.address);

    return {
      admin,
      recorder,
      outsider,
      hospitalRegistry,
      requestLedger,
      consentRegistry,
      reportRegistry,
    };
  }

  it("HospitalRegistry enforces admin-only add/remove verified hospitals", async function () {
    const { admin, outsider, hospitalRegistry } = await deployFixture();
    const hospId = ethers.keccak256(ethers.toUtf8Bytes("hospital-aiims-uuid"));
    const regHash = ethers.keccak256(ethers.toUtf8Bytes("DL-REG-001"));

    await expect(
      hospitalRegistry.connect(outsider).addHospital(hospId, regHash)
    ).to.be.reverted;

    await expect(
      hospitalRegistry.connect(admin).addHospital(hospId, regHash)
    ).to.emit(hospitalRegistry, "HospitalVerified");

    expect(await hospitalRegistry.isVerified(hospId)).to.equal(true);

    await expect(
      hospitalRegistry.connect(outsider).removeHospital(hospId)
    ).to.be.reverted;

    await expect(
      hospitalRegistry.connect(admin).removeHospital(hospId)
    ).to.emit(hospitalRegistry, "HospitalRemoved");

    expect(await hospitalRegistry.isVerified(hospId)).to.equal(false);
  });

  it("RequestLedger records lifecycle events without patient PII and blocks unauthorized writers", async function () {
    const { recorder, outsider, requestLedger } = await deployFixture();
    const reqId = ethers.keccak256(ethers.toUtf8Bytes("req-101"));
    const originHosp = ethers.keccak256(ethers.toUtf8Bytes("hosp-origin"));
    const respHosp = ethers.keccak256(ethers.toUtf8Bytes("hosp-responder"));
    const ts = Math.floor(Date.now() / 1000);

    await expect(
      requestLedger.connect(outsider).recordRequestRaised(reqId, originHosp, 10, ts)
    ).to.be.reverted;

    await expect(
      requestLedger.connect(recorder).recordRequestRaised(reqId, originHosp, 10, ts)
    )
      .to.emit(requestLedger, "RequestRaised")
      .withArgs(reqId, originHosp, 10, ts);

    await expect(
      requestLedger.connect(recorder).recordRadiusExpanded(reqId, originHosp, 25, ts + 120)
    )
      .to.emit(requestLedger, "RadiusExpanded")
      .withArgs(reqId, originHosp, 25, ts + 120);

    await expect(
      requestLedger.connect(recorder).recordRequestAccepted(reqId, respHosp, 25, ts + 180)
    )
      .to.emit(requestLedger, "RequestAccepted")
      .withArgs(reqId, respHosp, 25, ts + 180);

    await expect(
      requestLedger.connect(recorder).recordRequestClosed(reqId, originHosp, ts + 300)
    )
      .to.emit(requestLedger, "RequestClosed")
      .withArgs(reqId, originHosp, ts + 300);

    const proof = await requestLedger.getRequestProof(reqId);
    expect(proof.exists).to.equal(true);
    expect(proof.originHospitalId).to.equal(originHosp);
    expect(proof.acceptedHospitalId).to.equal(respHosp);
    expect(proof.currentRadiusKm).to.equal(25);
    expect(proof.closed).to.equal(true);
    expect(proof.eventCount).to.equal(4);
  });

  it("ConsentRegistry grants, expires, and revokes hashed consents", async function () {
    const { recorder, outsider, consentRegistry } = await deployFixture();
    const consentId = ethers.keccak256(ethers.toUtf8Bytes("consent-55"));
    const patientIdHash = ethers.sha256(ethers.toUtf8Bytes("patient-uuid-42"));
    const hospitalId = ethers.keccak256(ethers.toUtf8Bytes("hosp-1"));
    const purposeHash = ethers.keccak256(ethers.toUtf8Bytes("oncology_second_opinion"));
    const latest = await time.latest();
    const expiresAt = latest + 3600;

    await expect(
      consentRegistry
        .connect(outsider)
        .grantConsent(consentId, patientIdHash, hospitalId, purposeHash, expiresAt)
    ).to.be.reverted;

    await expect(
      consentRegistry
        .connect(recorder)
        .grantConsent(consentId, patientIdHash, hospitalId, purposeHash, expiresAt)
    ).to.emit(consentRegistry, "ConsentGranted");

    expect(await consentRegistry.isConsentActive(consentId)).to.equal(true);

    // Revoking takes effect immediately
    await expect(
      consentRegistry.connect(recorder).revokeConsent(consentId)
    ).to.emit(consentRegistry, "ConsentRevoked");

    expect(await consentRegistry.isConsentActive(consentId)).to.equal(false);

    // Expiry also deactivates consent automatically
    const consentId2 = ethers.keccak256(ethers.toUtf8Bytes("consent-56"));
    const exp2 = (await time.latest()) + 60;
    await consentRegistry
      .connect(recorder)
      .grantConsent(consentId2, patientIdHash, hospitalId, purposeHash, exp2);
    expect(await consentRegistry.isConsentActive(consentId2)).to.equal(true);
    await time.increase(120);
    expect(await consentRegistry.isConsentActive(consentId2)).to.equal(false);
  });

  it("ReportRegistry stores SHA-256 report anchors without duplicates or PHI", async function () {
    const { recorder, outsider, reportRegistry } = await deployFixture();
    const reportId = ethers.keccak256(ethers.toUtf8Bytes("report-77"));
    const reportHash = ethers.sha256(ethers.toUtf8Bytes("encrypted-s3-blob"));
    const ownerRefHash = ethers.sha256(ethers.toUtf8Bytes("patient-uuid-42"));
    const hospitalId = ethers.keccak256(ethers.toUtf8Bytes("hosp-1"));
    const ts = Math.floor(Date.now() / 1000);

    await expect(
      reportRegistry
        .connect(outsider)
        .registerReport(reportId, reportHash, ownerRefHash, hospitalId, ts)
    ).to.be.reverted;

    await expect(
      reportRegistry
        .connect(recorder)
        .registerReport(reportId, reportHash, ownerRefHash, hospitalId, ts)
    )
      .to.emit(reportRegistry, "ReportRegistered")
      .withArgs(reportId, reportHash, ownerRefHash, hospitalId, ts);

    expect(await reportRegistry.verifyReportHash(reportId, reportHash)).to.equal(true);
    expect(
      await reportRegistry.verifyReportHash(
        reportId,
        ethers.sha256(ethers.toUtf8Bytes("tampered"))
      )
    ).to.equal(false);

    // Reject overwriting existing anchored report hash
    await expect(
      reportRegistry
        .connect(recorder)
        .registerReport(reportId, reportHash, ownerRefHash, hospitalId, ts)
    ).to.be.revertedWith("Report already anchored");
  });
});
