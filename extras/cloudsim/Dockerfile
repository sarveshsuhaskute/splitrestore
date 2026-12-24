FROM maven:3.9-eclipse-temurin-21
WORKDIR /sim
COPY pom.xml .
RUN mvn -q -B dependency:go-offline org.codehaus.mojo:exec-maven-plugin:3.5.0:help >/dev/null && mvn -q -B dependency:copy-dependencies -DoutputDirectory=/sim/lib
