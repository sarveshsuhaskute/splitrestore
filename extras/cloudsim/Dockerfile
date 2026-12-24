FROM maven:3.9.16-eclipse-temurin-21
WORKDIR /sim
COPY pom.xml .
RUN mvn -q -B dependency:copy-dependencies -DoutputDirectory=/sim/lib
COPY src ./src
RUN mkdir classes && javac -cp "lib/*" -d classes src/main/java/splitrestore/*.java
CMD ["timeout", "60", "java", "-cp", "classes:lib/*", "splitrestore.RecoverySimulation"]
