FROM ros:jazzy-ros-base

COPY companion_interfaces/package.xml /tmp/deps/companion_interfaces/package.xml
COPY companion_sim/package.xml /tmp/deps/companion_sim/package.xml
RUN apt-get update \
    && rosdep update --rosdistro "$ROS_DISTRO" \
    && rosdep install --from-paths /tmp/deps --ignore-src -y --rosdistro "$ROS_DISTRO" \
    && rm -rf /tmp/deps /var/lib/apt/lists/*

# gtk4-layer-shell (overlay mode) is the one dependency rosdep can't provide:
COPY scripts/install-gtk4-layer-shell.sh /tmp/
RUN apt-get update \
    && /tmp/install-gtk4-layer-shell.sh \
    && rm -rf /tmp/install-gtk4-layer-shell.sh /var/lib/apt/lists/*

ENV GSK_RENDERER=cairo
ENV PYTHONDONTWRITEBYTECODE=1

WORKDIR /ws
RUN echo 'source /opt/ros/jazzy/setup.bash' >> /root/.bashrc \
 && echo '[ -f /ws/install/setup.bash ] && source /ws/install/setup.bash' >> /root/.bashrc
